"""LangGraph 单次 5 分类路由编排：
jev_router（单次 JEV 请求直接输出 5 分类概率与选择）
  ├─ non_shopping    -> unknown_reject（直接回答「不知道」，不调 LLM）
  ├─ presale         -> PresaleAgent
  ├─ aftersale       -> AftersaleAgent
  ├─ logistics       -> LogisticsAgent
  └─ return_exchange -> ReturnExchangeAgent
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any, TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from agents import AGENT_REGISTRY, create_agent
from core.jev_client import classify_route
from schemas import AppConfig, CATEGORY_KEYS, CategoryKey, NON_SHOPPING_REPLY

UNKNOWN_AGENT_ID = "unknown_reject"
UNKNOWN_AGENT_LABEL = "非购物拒答"


class ChatGraphState(TypedDict, total=False):
    user_query: str
    history: list[dict[str, str]]
    config: AppConfig
    is_shopping: bool
    category: CategoryKey | None
    category_label: str | None
    route_decision: dict[str, Any]
    agent_id: str
    agent_label: str
    used_model: str
    reply: str
    reply_latency_ms: float


async def jev_router_node(state: ChatGraphState) -> ChatGraphState:
    """单次 JEV 5 分类路由节点：一次性判定非购物或 4 种购物细分类型。"""
    cfg = state["config"]
    decision = await classify_route(
        user_query=state["user_query"],
        history=state.get("history") or [],
        cfg=cfg.jev,
    )
    decision_dict = decision.to_dict()

    if not decision.is_shopping or decision.category is None:
        agent_id = UNKNOWN_AGENT_ID
        agent_label = UNKNOWN_AGENT_LABEL
        category_label = None
        used_model = "-"
    else:
        agent_cls = AGENT_REGISTRY[decision.category]
        agent_cfg = cfg.get_agent_config(decision.category)
        agent_id = agent_cls.agent_id
        agent_label = agent_cfg.display_name or agent_cls.default_display_name
        category_label = agent_cls.category_label
        used_model = agent_cfg.model

    writer = get_stream_writer()
    writer(
        {
            "event": "route_decision",
            "data": {
                "is_shopping": decision.is_shopping,
                "category": decision.category,
                "category_label": category_label,
                "route_decision": decision_dict,
                "agent_id": agent_id,
                "agent_label": agent_label,
                "used_model": used_model,
            },
        }
    )

    return {
        "is_shopping": decision.is_shopping,
        "category": decision.category,
        "category_label": category_label,
        "route_decision": decision_dict,
        "agent_id": agent_id,
        "agent_label": agent_label,
        "used_model": used_model,
    }


def _route_after_jev(state: ChatGraphState) -> str:
    if not state["is_shopping"]:
        return UNKNOWN_AGENT_ID
    category = state.get("category")
    if category is None or category not in AGENT_REGISTRY:
        raise RuntimeError(f"无效的购物分类路由目标: {category!r}")
    return AGENT_REGISTRY[category].agent_id


async def unknown_reject_node(state: ChatGraphState) -> ChatGraphState:
    """非购物短路节点：直接回复固定文案「不知道」，不调用任何对话模型。"""
    payload = {
        "is_shopping": False,
        "category": None,
        "category_label": None,
        "route_decision": state["route_decision"],
        "agent_id": UNKNOWN_AGENT_ID,
        "agent_label": UNKNOWN_AGENT_LABEL,
        "used_model": "-",
        "reply": NON_SHOPPING_REPLY,
        "reply_latency_ms": 0.0,
    }
    writer = get_stream_writer()
    writer({"event": "done", "data": payload})
    return {
        "reply": NON_SHOPPING_REPLY,
        "reply_latency_ms": 0.0,
    }


def _make_category_agent_node(category: CategoryKey):
    """通过工厂为 4 个子类 Agent 生成对应的 LangGraph 节点函数，消除重复代码。"""
    agent_cls = AGENT_REGISTRY[category]

    async def _node(state: ChatGraphState) -> ChatGraphState:
        cfg = state["config"].get_agent_config(category)
        agent = create_agent(category, cfg)
        writer = get_stream_writer()

        def _emit_token(delta: str) -> None:
            writer({"event": "token", "data": {"text": delta}})

        def _emit_status(info: dict[str, Any]) -> None:
            writer(
                {
                    "event": "status",
                    "data": {
                        "phase": info.get("phase", "thinking"),
                        "reasoning_chars": int(info.get("reasoning_chars") or 0),
                        "agent_label": agent.display_name,
                        "used_model": cfg.model,
                    },
                }
            )

        result = await agent.run(
            user_query=state["user_query"],
            history=state.get("history") or [],
            on_token=_emit_token,
            on_status=_emit_status,
        )
        done_payload = {
            "is_shopping": True,
            "category": result.category,
            "category_label": agent_cls.category_label,
            "route_decision": state["route_decision"],
            "agent_id": result.agent_id,
            "agent_label": result.agent_label,
            "used_model": result.used_model,
            "reply": result.reply,
            "reply_latency_ms": result.latency_ms,
        }
        writer({"event": "done", "data": done_payload})
        return {
            "agent_id": result.agent_id,
            "agent_label": result.agent_label,
            "used_model": result.used_model,
            "reply": result.reply,
            "reply_latency_ms": result.latency_ms,
        }

    _node.__name__ = f"{agent_cls.agent_id}_node"
    return _node


def build_chat_graph():
    builder = StateGraph(ChatGraphState)

    builder.add_node("jev_router", jev_router_node)
    builder.add_node(UNKNOWN_AGENT_ID, unknown_reject_node)

    edge_map: dict[str, str] = {UNKNOWN_AGENT_ID: UNKNOWN_AGENT_ID}
    for cat in CATEGORY_KEYS:
        node_name = AGENT_REGISTRY[cat].agent_id
        builder.add_node(node_name, _make_category_agent_node(cat))
        builder.add_edge(node_name, END)
        edge_map[node_name] = node_name

    builder.add_edge(START, "jev_router")
    builder.add_conditional_edges("jev_router", _route_after_jev, edge_map)
    builder.add_edge(UNKNOWN_AGENT_ID, END)
    return builder.compile()


chat_graph = build_chat_graph()


async def run_chat_once(
    user_query: str,
    history: list[dict[str, str]],
    cfg: AppConfig,
) -> dict[str, Any]:
    """同步调用单次 5 分类 LangGraph 状态图。"""
    result = await chat_graph.ainvoke(
        {
            "user_query": user_query,
            "history": history,
            "config": cfg,
        }
    )
    return {
        "is_shopping": result["is_shopping"],
        "category": result.get("category"),
        "category_label": result.get("category_label"),
        "route_decision": result["route_decision"],
        "agent_id": result["agent_id"],
        "agent_label": result["agent_label"],
        "used_model": result["used_model"],
        "reply": result["reply"],
        "reply_latency_ms": result["reply_latency_ms"],
    }


async def stream_chat_events(
    user_query: str,
    history: list[dict[str, str]],
    cfg: AppConfig,
) -> AsyncIterator[dict[str, Any]]:
    """通过 LangGraph custom stream 实时输出 route_decision -> [status* -> token*] -> done。"""
    async for event in chat_graph.astream(
        {
            "user_query": user_query,
            "history": history,
            "config": cfg,
        },
        stream_mode="custom",
    ):
        if isinstance(event, dict) and "event" in event:
            yield event
