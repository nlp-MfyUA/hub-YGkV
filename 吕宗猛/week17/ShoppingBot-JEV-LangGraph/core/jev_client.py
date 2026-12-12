"""jev 决策模型（decision-model）单次 5 分类异步客户端。"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass

from core.http_pool import http_pool
from schemas import (
    CategoryKey,
    JevModelConfig,
    NON_SHOPPING_REPLY,
    ROUTE_CHOICES,
    RouteChoice,
    redact_secrets,
    validate_http_url,
)


@dataclass(frozen=True)
class JevRouteDecision:
    choice: RouteChoice
    is_shopping: bool
    category: CategoryKey | None
    confidence: float
    probabilities: dict[str, float]
    latency_ms: float
    request_id: str
    model: str
    input_tokens: int | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def _build_state_payload(
    user_query: str,
    history: list[dict[str, str]],
    history_rounds: int,
) -> dict:
    """将当前提问与清洗后的近期有效历史打包进 JEV state（剔除纯拒答轮次避免误导）。"""
    state: dict = {"user_query": user_query.strip()}
    if not history or history_rounds <= 0:
        return state

    compact: list[dict[str, str]] = []
    for item in history[-(history_rounds * 2) :]:
        role = item.get("role", "")
        content = (item.get("content") or "").strip()
        if role not in {"user", "assistant"} or not content:
            continue
        if role == "assistant" and content == NON_SHOPPING_REPLY:
            continue
        compact.append(
            {
                "role": role,
                "content": content[:200] + ("..." if len(content) > 200 else ""),
            }
        )
    if compact:
        state["recent_dialogue"] = compact
    return state


async def classify_route(
    user_query: str,
    history: list[dict[str, str]],
    cfg: JevModelConfig,
) -> JevRouteDecision:
    """单次调用 JEV 决策模型，直接从 5 个互斥类别（非购物 + 4 类购物）中得出路由结果。"""
    endpoint = validate_http_url(cfg.endpoint, "JEV Endpoint")
    api_key = cfg.api_key.strip()
    if not api_key:
        raise ValueError("JEV 决策模型 API Key 未配置，请在「模型配置」页面填写")

    payload = {
        "model": cfg.model,
        "state": _build_state_payload(user_query, history, cfg.history_rounds),
        "questions": {
            "route": {
                "type": "choice",
                "instructions": cfg.route_instructions,
                "criteria": cfg.route_criteria_map(),
            }
        },
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    client = await http_pool.get_http_client(endpoint, cfg.timeout_sec)
    t0 = time.perf_counter()
    try:
        resp = await client.post(endpoint, headers=headers, json=payload)
    except Exception as exc:
        raise RuntimeError(
            f"JEV 决策请求失败: {redact_secrets(str(exc), [api_key])}"
        ) from exc

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    if resp.status_code != 200:
        detail = redact_secrets(resp.text[:360].strip(), [api_key])
        raise RuntimeError(f"JEV 决策接口返回 HTTP {resp.status_code}: {detail}")

    try:
        data = resp.json()
    except Exception as exc:
        raise RuntimeError("JEV 决策接口返回非 JSON 内容") from exc

    answer = (data.get("answers") or {}).get("route")
    if not isinstance(answer, dict) or "choice" not in answer:
        raise RuntimeError("JEV 返回缺少 answers.route.choice")

    choice_str = str(answer["choice"]).strip()
    if choice_str not in ROUTE_CHOICES:
        raise RuntimeError(
            f"JEV 返回未预期的 choice={choice_str!r}，允许范围={ROUTE_CHOICES}"
        )
    choice: RouteChoice = choice_str  # type: ignore[assignment]
    is_shopping = choice != "non_shopping"
    category: CategoryKey | None = choice if is_shopping else None  # type: ignore[assignment]

    probs_raw = answer.get("probabilities") or {}
    probabilities = {
        str(k): round(float(v), 6)
        for k, v in probs_raw.items()
        if isinstance(v, (int, float))
    }
    confidence = float(answer.get("confidence", probabilities.get(choice, 0.0)))
    latency_ms = float(data.get("latency_ms", elapsed_ms))
    usage = data.get("usage") or {}
    input_tokens = usage.get("input_tokens")

    return JevRouteDecision(
        choice=choice,
        is_shopping=is_shopping,
        category=category,
        confidence=round(confidence, 6),
        probabilities=probabilities,
        latency_ms=round(latency_ms, 1),
        request_id=str(data.get("request_id", "")),
        model=str(data.get("model", cfg.model)),
        input_tokens=int(input_tokens) if isinstance(input_tokens, int) else None,
    )


async def test_jev_connection(cfg: JevModelConfig) -> dict:
    """配置页测活：单次 5 分类探测并返回延迟与命中结果。"""
    decision = await classify_route(
        user_query="衣服试穿偏小，吊牌还在，想走七天无理由换大一码怎么操作？",
        history=[],
        cfg=cfg,
    )
    return {
        "ok": True,
        "model": decision.model,
        "latency_ms": decision.latency_ms,
        "choice": decision.choice,
        "confidence": decision.confidence,
        "request_id": decision.request_id,
    }
