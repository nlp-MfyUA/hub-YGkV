"""购物专业 Agent 抽象父类：集中封装通用属性、上下文清洗、消息组装与流式执行。"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, ClassVar

from core.llm_client import chat_stream
from schemas import AgentModelConfig, CATEGORY_KEYS, CategoryKey, NON_SHOPPING_REPLY


@dataclass(frozen=True)
class AgentReply:
    category: CategoryKey
    agent_id: str
    agent_label: str
    used_model: str
    reply: str
    latency_ms: float


class BaseShoppingAgent(ABC):
    """所有购物专业 Agent 的公共抽象基类。"""

    category: ClassVar[CategoryKey]
    agent_id: ClassVar[str]
    category_label: ClassVar[str]
    default_display_name: ClassVar[str]
    default_temperature: ClassVar[float] = 0.5
    default_max_tokens: ClassVar[int] = 4096
    default_system_prompt: ClassVar[str]

    def __init_subclass__(cls, **kwargs) -> None:
        super().__init_subclass__(**kwargs)
        # 仅在非抽象具体子类上执行契约校验，提前拦截漏配属性
        if getattr(cls, "__abstractmethods__", None):
            return
        for attr in (
            "category",
            "agent_id",
            "category_label",
            "default_display_name",
            "default_system_prompt",
        ):
            val = getattr(cls, attr, None)
            if not isinstance(val, str) or not val.strip():
                raise TypeError(f"子类 {cls.__name__} 必须声明非空类属性 {attr!r}")
        if cls.category not in CATEGORY_KEYS:
            raise TypeError(
                f"子类 {cls.__name__} 的 category={cls.category!r} 不在允许集合 {CATEGORY_KEYS} 内"
            )

    def __init__(
        self,
        config: AgentModelConfig,
        *,
        max_history_messages: int = 12,
        max_history_item_chars: int = 1200,
    ) -> None:
        self.config = config
        self.max_history_messages = max(0, max_history_messages)
        self.max_history_item_chars = max(100, max_history_item_chars)

    @property
    def display_name(self) -> str:
        return self.config.display_name.strip() or self.default_display_name

    @classmethod
    def default_config(
        cls,
        *,
        base_url: str,
        api_key: str,
        model: str,
    ) -> AgentModelConfig:
        """按子类默认属性生成开箱即用的 AgentModelConfig。"""
        return AgentModelConfig(
            display_name=cls.default_display_name,
            base_url=base_url,
            api_key=api_key,
            model=model,
            temperature=cls.default_temperature,
            max_tokens=cls.default_max_tokens,
            system_prompt=cls.default_system_prompt,
        )

    @classmethod
    @abstractmethod
    def get_service_focus(cls) -> str:
        """子类必须声明其核心服务侧重点，用于接口元数据与前端展示。"""

    def get_system_prompt(self) -> str:
        custom = (self.config.system_prompt or "").strip()
        return custom or self.default_system_prompt.strip()

    def sanitize_history(
        self, history: list[dict[str, str]] | None
    ) -> list[dict[str, str]]:
        """清洗历史对话：过滤非法角色与纯拒答记录，限制长度防上下文膨胀。"""
        if not history or self.max_history_messages == 0:
            return []
        cleaned: list[dict[str, str]] = []
        for item in history[-self.max_history_messages :]:
            if not isinstance(item, dict):
                continue
            role = item.get("role")
            content = (item.get("content") or "").strip()
            if role not in {"user", "assistant"} or not content:
                continue
            if role == "assistant" and content == NON_SHOPPING_REPLY:
                continue
            if len(content) > self.max_history_item_chars:
                content = content[: self.max_history_item_chars] + "..."
            cleaned.append({"role": role, "content": content})
        return cleaned

    def prepare_user_prompt(self, user_query: str) -> str:
        """模板钩子：子类可按需加工用户输入，默认做首尾空白清洗。"""
        cleaned = (user_query or "").strip()
        if not cleaned:
            raise ValueError("用户提问内容不能为空")
        return cleaned

    def build_messages(
        self,
        user_query: str,
        history: list[dict[str, str]] | None = None,
    ) -> list[dict[str, str]]:
        """统一组装 OpenAI 兼容 messages。"""
        messages: list[dict[str, str]] = []
        sys_prompt = self.get_system_prompt()
        if sys_prompt:
            messages.append({"role": "system", "content": sys_prompt})
        messages.extend(self.sanitize_history(history))
        messages.append({"role": "user", "content": self.prepare_user_prompt(user_query)})
        return messages

    async def run(
        self,
        user_query: str,
        history: list[dict[str, str]] | None = None,
        on_token: Callable[[str], None] | None = None,
        on_status: Callable[[dict[str, Any]], None] | None = None,
    ) -> AgentReply:
        """模板方法主入口：执行流式推理并返回结构化 AgentReply。"""
        messages = self.build_messages(user_query, history)
        chunks: list[str] = []
        t0 = time.perf_counter()
        async for delta in chat_stream(messages, self.config, on_status=on_status):
            chunks.append(delta)
            if on_token is not None:
                on_token(delta)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        return AgentReply(
            category=self.category,
            agent_id=self.agent_id,
            agent_label=self.display_name,
            used_model=self.config.model,
            reply="".join(chunks).strip(),
            latency_ms=elapsed_ms,
        )
