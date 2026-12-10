"""运行期配置存储：.env 默认值派生、原子持久化、并发安全与密钥脱敏。"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv

from agents import AGENT_REGISTRY, list_agent_metadata
from schemas import (
    AgentConfigPatch,
    AgentModelConfig,
    AppConfig,
    AppConfigPatch,
    CATEGORY_KEYS,
    CategoryKey,
    DEFAULT_JEV_ENDPOINT,
    DEFAULT_JEV_MODEL,
    DEFAULT_LLM_BASE_URL,
    DEFAULT_LLM_MODEL,
    JevConfigPatch,
    JevModelConfig,
    mask_api_key,
)

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
CONFIG_FILE = DATA_DIR / "runtime_config.json"

ResetScope = Literal["all", "jev", "presale", "aftersale", "logistics", "return_exchange"]

load_dotenv(BASE_DIR / ".env")


def build_default_config() -> AppConfig:
    """从 .env 与 AGENT_REGISTRY 派生完整默认配置（JEV + 4 个购物专业 Agent）。"""
    jev_endpoint = os.getenv("JEV_ENDPOINT", DEFAULT_JEV_ENDPOINT).strip()
    jev_api_key = os.getenv("JEV_API_KEY", "").strip()
    jev_model = os.getenv("JEV_MODEL", DEFAULT_JEV_MODEL).strip()

    llm_base_url = os.getenv("DEFAULT_LLM_BASE_URL", DEFAULT_LLM_BASE_URL).strip()
    llm_api_key = os.getenv("DEFAULT_LLM_API_KEY", "").strip()
    llm_model = os.getenv("DEFAULT_LLM_MODEL", DEFAULT_LLM_MODEL).strip()

    agents_cfg: dict[CategoryKey, AgentModelConfig] = {
        cat: cls.default_config(
            base_url=llm_base_url,
            api_key=llm_api_key,
            model=llm_model,
        )
        for cat, cls in AGENT_REGISTRY.items()
    }

    return AppConfig(
        jev=JevModelConfig(
            endpoint=jev_endpoint,
            api_key=jev_api_key,
            model=jev_model,
        ),
        agents=agents_cfg,
    )


def _merge_api_key(current: str, incoming: str | None, clear_flag: bool) -> str:
    if clear_flag:
        return ""
    if incoming is None:
        return current
    cleaned = incoming.strip()
    return cleaned if cleaned else current


def apply_jev_patch(current: JevModelConfig, patch: JevConfigPatch | None) -> JevModelConfig:
    if patch is None:
        return current.model_copy(deep=True)
    data = current.model_dump()
    for field in (
        "endpoint",
        "model",
        "timeout_sec",
        "history_rounds",
        "route_instructions",
        "non_shopping_criteria",
        "presale_criteria",
        "aftersale_criteria",
        "logistics_criteria",
        "return_exchange_criteria",
    ):
        val = getattr(patch, field)
        if val is not None:
            data[field] = val.strip() if isinstance(val, str) else val
    data["api_key"] = _merge_api_key(current.api_key, patch.api_key, patch.clear_api_key)
    return JevModelConfig(**data)


def apply_agent_patch(
    current: AgentModelConfig, patch: AgentConfigPatch | None
) -> AgentModelConfig:
    if patch is None:
        return current.model_copy(deep=True)
    data = current.model_dump()
    for field in (
        "display_name",
        "base_url",
        "model",
        "temperature",
        "max_tokens",
        "timeout_sec",
        "system_prompt",
    ):
        val = getattr(patch, field)
        if val is not None:
            if isinstance(val, str) and field != "system_prompt":
                data[field] = val.strip()
            else:
                data[field] = val
    data["api_key"] = _merge_api_key(current.api_key, patch.api_key, patch.clear_api_key)
    return AgentModelConfig(**data)


def to_public_dict(cfg: AppConfig) -> dict:
    """转为前端安全视图：剥离明文 api_key，附带脱敏预览与 4 个 Agent 元信息。"""
    raw = cfg.model_dump()

    jev_secret = raw["jev"].pop("api_key", "")
    raw["jev"]["has_api_key"] = bool(jev_secret)
    raw["jev"]["api_key_masked"] = mask_api_key(jev_secret)

    for cat in CATEGORY_KEYS:
        agent_raw = raw["agents"][cat]
        secret = agent_raw.pop("api_key", "")
        agent_raw["has_api_key"] = bool(secret)
        agent_raw["api_key_masked"] = mask_api_key(secret)

    raw["agent_meta"] = list_agent_metadata()
    return raw


class ConfigStore:
    """线程安全的运行期配置管理器，读返回快照、写采用唯一临时文件原子替换。"""

    def __init__(self, path: Path = CONFIG_FILE) -> None:
        self._path = path
        self._lock = threading.RLock()
        self._config: AppConfig = self._load_initial()

    def _load_initial(self) -> AppConfig:
        defaults = build_default_config()
        if not self._path.exists():
            return defaults
        try:
            stored = json.loads(self._path.read_text(encoding="utf-8"))
            if not isinstance(stored, dict):
                return defaults

            merged = defaults.model_dump()

            # 兼容旧结构：仅合入 JevModelConfig 已声明的字段
            stored_jev = stored.get("jev")
            if isinstance(stored_jev, dict):
                valid_jev_fields = set(JevModelConfig.model_fields.keys())
                for k, v in stored_jev.items():
                    if k in valid_jev_fields and v is not None:
                        merged["jev"][k] = v

            stored_agents = stored.get("agents")
            if isinstance(stored_agents, dict):
                valid_agent_fields = set(AgentModelConfig.model_fields.keys())
                for cat in CATEGORY_KEYS:
                    cat_data = stored_agents.get(cat)
                    if isinstance(cat_data, dict):
                        for k, v in cat_data.items():
                            if k in valid_agent_fields and v is not None:
                                merged["agents"][cat][k] = v

            return AppConfig(**merged)
        except Exception:
            # 配置文件损坏或格式不兼容时安全回退到 .env 默认值
            return defaults

    def _persist(self, cfg: AppConfig) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(cfg.model_dump(), ensure_ascii=False, indent=2)
        fd, tmp_name = tempfile.mkstemp(
            dir=str(self._path.parent),
            prefix=".runtime_cfg_",
            suffix=".tmp",
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fp:
                fp.write(payload)
            os.replace(tmp_name, self._path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    def get(self) -> AppConfig:
        with self._lock:
            return self._config.model_copy(deep=True)

    def get_public(self) -> dict:
        snapshot = self.get()
        return to_public_dict(snapshot)

    def update(self, patch: AppConfigPatch) -> AppConfig:
        with self._lock:
            new_jev = apply_jev_patch(self._config.jev, patch.jev)
            new_agents: dict[CategoryKey, AgentModelConfig] = {}
            patch_agents = patch.agents or {}
            for cat in CATEGORY_KEYS:
                new_agents[cat] = apply_agent_patch(
                    self._config.agents[cat],
                    patch_agents.get(cat),
                )
            updated = AppConfig(jev=new_jev, agents=new_agents)
            self._persist(updated)
            self._config = updated
            return updated.model_copy(deep=True)

    def reset(self, scope: ResetScope = "all") -> AppConfig:
        with self._lock:
            defaults = build_default_config()
            if scope == "all":
                updated = defaults
            elif scope == "jev":
                updated = self._config.model_copy(deep=True)
                updated.jev = defaults.jev
            else:
                updated = self._config.model_copy(deep=True)
                updated.agents[scope] = defaults.agents[scope]
            self._persist(updated)
            self._config = updated
            return updated.model_copy(deep=True)


config_store = ConfigStore()
