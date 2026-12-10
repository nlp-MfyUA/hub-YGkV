"""购物专业 Agent 注册表与统一工厂。"""

from __future__ import annotations

from agents.aftersale_agent import AftersaleAgent
from agents.base import AgentReply, BaseShoppingAgent
from agents.logistics_agent import LogisticsAgent
from agents.presale_agent import PresaleAgent
from agents.return_exchange_agent import ReturnExchangeAgent
from schemas import AgentModelConfig, CategoryKey

AGENT_REGISTRY: dict[CategoryKey, type[BaseShoppingAgent]] = {
    "presale": PresaleAgent,
    "aftersale": AftersaleAgent,
    "logistics": LogisticsAgent,
    "return_exchange": ReturnExchangeAgent,
}


def create_agent(category: CategoryKey, config: AgentModelConfig) -> BaseShoppingAgent:
    """根据购物类型实例化对应的子类 Agent。"""
    agent_cls = AGENT_REGISTRY.get(category)
    if agent_cls is None:
        raise KeyError(f"未注册的购物类型 Agent: {category!r}")
    return agent_cls(config)


def list_agent_metadata() -> list[dict[str, str]]:
    """导出 4 个购物 Agent 的结构化元信息供前端动态渲染。"""
    return [
        {
            "category": cat,
            "agent_id": cls.agent_id,
            "category_label": cls.category_label,
            "default_display_name": cls.default_display_name,
            "service_focus": cls.get_service_focus(),
        }
        for cat, cls in AGENT_REGISTRY.items()
    ]


__all__ = [
    "AGENT_REGISTRY",
    "AgentReply",
    "AftersaleAgent",
    "BaseShoppingAgent",
    "LogisticsAgent",
    "PresaleAgent",
    "ReturnExchangeAgent",
    "create_agent",
    "list_agent_metadata",
]
