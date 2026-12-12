"""核心数据模型、安全校验（URL 协议白名单 / 密钥脱敏）与单次 5 分类常量定义。"""

from __future__ import annotations

from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, Field, field_validator

CategoryKey = Literal["presale", "aftersale", "logistics", "return_exchange"]
CATEGORY_KEYS: tuple[CategoryKey, ...] = (
    "presale",
    "aftersale",
    "logistics",
    "return_exchange",
)
RouteChoice = Literal[
    "non_shopping",
    "presale",
    "aftersale",
    "logistics",
    "return_exchange",
]
ROUTE_CHOICES: tuple[RouteChoice, ...] = ("non_shopping", *CATEGORY_KEYS)
ConfigRole = Literal["jev", "presale", "aftersale", "logistics", "return_exchange"]

NON_SHOPPING_REPLY = "不知道"

DEFAULT_JEV_ENDPOINT = (
    "https://your-jev-endpoint.example.com/compatible-mode/v1/systemone"
)
DEFAULT_JEV_MODEL = "decision-model"
DEFAULT_LLM_BASE_URL = "https://api.example.com/v1"
DEFAULT_LLM_MODEL = "your-chat-model"

DEFAULT_ROUTE_INSTRUCTIONS = (
    "判断用户的当前提问（结合近期对话上下文）属于哪一类。"
    "如果与个人网购或商品消费无关（如行业宏观研究、金融投资、编程技术、科学百科、电脑系统维修、公共交通或日常闲聊），"
    "必须选 non_shopping；如果是购物消费相关问题，在四个购物服务类型中选最匹配的一项；"
    "凡涉及取消订单退款、退货、换货、仅退款或七天无理由的诉求优先归类为 return_exchange。"
)

DEFAULT_ROUTE_CRITERIA: dict[RouteChoice, str] = {
    "non_shopping": (
        "非购物问题：与个人网购/商品消费无关的编程技术、科学百科、行业报告、金融投资、"
        "日常闲聊、电脑系统操作、公共交通或其他通用领域问题"
    ),
    "presale": (
        "售前咨询：下单前的商品参数、材质尺码、选品推荐、现货库存、价格优惠、"
        "活动规则、发票或下单前发货周期咨询"
    ),
    "aftersale": (
        "售后服务：收货后的商品故障排查、质量维修、保修质保、配件补发、安装使用指导或非退换类投诉"
    ),
    "logistics": (
        "物流配送：已下单/已发货后的快递单号、揽收延迟、物流停滞催件、在途拦截改址、异常签收或丢件排查"
    ),
    "return_exchange": (
        "退换货：取消订单退款、申请退货、换货、仅退款、七天无理由退货条件、"
        "运费险理赔、破损退货退款或退款到账进度"
    ),
}


def validate_http_url(url: str, field_name: str = "URL") -> str:
    """校验 URL 仅允许 http/https 且包含合法主机名，防止非法协议与控制字符注入。"""
    cleaned = (url or "").strip()
    if not cleaned:
        raise ValueError(f"{field_name} 不能为空")
    if any(ord(ch) < 32 or ch.isspace() for ch in cleaned):
        raise ValueError(f"{field_name} 包含非法空白或控制字符")
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError(f"{field_name} 仅支持 http:// 或 https:// 协议")
    if not parsed.hostname:
        raise ValueError(f"{field_name} 缺少有效的主机名")
    return cleaned


def mask_api_key(secret: str) -> str:
    """对 API Key 做脱敏展示，避免明文暴露在前端或日志中。"""
    cleaned = (secret or "").strip()
    if not cleaned:
        return ""
    if len(cleaned) <= 8:
        return "*" * len(cleaned)
    return f"{cleaned[:6]}****{cleaned[-4:]}"


def redact_secrets(text: str, secrets: list[str]) -> str:
    """过滤错误消息中可能意外带出的密钥明文。"""
    result = text
    for secret in secrets:
        cleaned = (secret or "").strip()
        if len(cleaned) >= 6 and cleaned in result:
            result = result.replace(cleaned, mask_api_key(cleaned))
    return result


class JevModelConfig(BaseModel):
    endpoint: str = Field(default=DEFAULT_JEV_ENDPOINT)
    api_key: str = Field(default="")
    model: str = Field(default=DEFAULT_JEV_MODEL)
    timeout_sec: float = Field(default=20.0, ge=2.0, le=120.0)
    history_rounds: int = Field(default=3, ge=0, le=10)
    route_instructions: str = Field(default=DEFAULT_ROUTE_INSTRUCTIONS)
    non_shopping_criteria: str = Field(default=DEFAULT_ROUTE_CRITERIA["non_shopping"])
    presale_criteria: str = Field(default=DEFAULT_ROUTE_CRITERIA["presale"])
    aftersale_criteria: str = Field(default=DEFAULT_ROUTE_CRITERIA["aftersale"])
    logistics_criteria: str = Field(default=DEFAULT_ROUTE_CRITERIA["logistics"])
    return_exchange_criteria: str = Field(
        default=DEFAULT_ROUTE_CRITERIA["return_exchange"]
    )

    @field_validator("endpoint")
    @classmethod
    def _check_endpoint(cls, value: str) -> str:
        return validate_http_url(value, "JEV Endpoint")

    @field_validator("model")
    @classmethod
    def _check_model(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("JEV 模型名称不能为空")
        return cleaned

    def route_criteria_map(self) -> dict[RouteChoice, str]:
        return {
            "non_shopping": self.non_shopping_criteria,
            "presale": self.presale_criteria,
            "aftersale": self.aftersale_criteria,
            "logistics": self.logistics_criteria,
            "return_exchange": self.return_exchange_criteria,
        }


class AgentModelConfig(BaseModel):
    display_name: str
    base_url: str = Field(default=DEFAULT_LLM_BASE_URL)
    api_key: str = Field(default="")
    model: str = Field(default=DEFAULT_LLM_MODEL)
    temperature: float = Field(default=0.5, ge=0.0, le=2.0)
    max_tokens: int = Field(default=4096, ge=64, le=32768)
    timeout_sec: float = Field(default=60.0, ge=5.0, le=300.0)
    system_prompt: str = Field(default="")

    @field_validator("display_name", "model")
    @classmethod
    def _check_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("展示名称与模型名称不能为空")
        return cleaned

    @field_validator("base_url")
    @classmethod
    def _check_base_url(cls, value: str) -> str:
        return validate_http_url(value, "Agent Base URL")


class AppConfig(BaseModel):
    jev: JevModelConfig
    agents: dict[CategoryKey, AgentModelConfig]

    def get_agent_config(self, category: CategoryKey) -> AgentModelConfig:
        if category not in self.agents:
            raise KeyError(f"未找到购物类型 {category} 对应的 Agent 配置")
        return self.agents[category]

    def all_secrets(self) -> list[str]:
        secrets = [self.jev.api_key]
        secrets.extend(cfg.api_key for cfg in self.agents.values())
        return [s for s in secrets if s]


class JevConfigPatch(BaseModel):
    endpoint: str | None = None
    api_key: str | None = None
    clear_api_key: bool = False
    model: str | None = None
    timeout_sec: float | None = Field(default=None, ge=2.0, le=120.0)
    history_rounds: int | None = Field(default=None, ge=0, le=10)
    route_instructions: str | None = None
    non_shopping_criteria: str | None = None
    presale_criteria: str | None = None
    aftersale_criteria: str | None = None
    logistics_criteria: str | None = None
    return_exchange_criteria: str | None = None


class AgentConfigPatch(BaseModel):
    display_name: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    clear_api_key: bool = False
    model: str | None = None
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    max_tokens: int | None = Field(default=None, ge=64, le=32768)
    timeout_sec: float | None = Field(default=None, ge=5.0, le=300.0)
    system_prompt: str | None = None


class AppConfigPatch(BaseModel):
    jev: JevConfigPatch | None = None
    agents: dict[CategoryKey, AgentConfigPatch] | None = None
