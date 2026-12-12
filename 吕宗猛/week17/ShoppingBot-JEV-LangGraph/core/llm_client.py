"""OpenAI 兼容对话模型客户端：复用连接池、流式输出、空正文诊断与模型拉取。"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Callable
from typing import Any

from core.http_pool import http_pool
from schemas import AgentModelConfig, redact_secrets, validate_http_url


async def chat_complete(
    messages: list[dict[str, str]],
    cfg: AgentModelConfig,
) -> tuple[str, float]:
    """非流式补全（主要用于轻量连通性探针）。"""
    client = await http_pool.get_openai_client(
        base_url=cfg.base_url,
        api_key=cfg.api_key,
        timeout_sec=cfg.timeout_sec,
    )
    t0 = time.perf_counter()
    try:
        resp = await client.chat.completions.create(
            model=cfg.model,
            messages=messages,
            temperature=cfg.temperature,
            max_tokens=cfg.max_tokens,
        )
    except Exception as exc:
        raise RuntimeError(
            f"模型调用失败（{cfg.model}）: {redact_secrets(str(exc), [cfg.api_key])}"
        ) from exc

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    content = (resp.choices[0].message.content or "").strip() if resp.choices else ""
    if not content:
        finish = resp.choices[0].finish_reason if resp.choices else None
        raise RuntimeError(
            f"模型 {cfg.model} 返回空内容（finish_reason={finish}），请检查 Max Tokens 或模型状态。"
        )
    return content, elapsed_ms


async def chat_stream(
    messages: list[dict[str, str]],
    cfg: AgentModelConfig,
    on_status: Callable[[dict[str, Any]], None] | None = None,
) -> AsyncIterator[str]:
    """流式补全：逐片产出正文 delta，实时节流透传思考心跳，并对空回复显式报错。"""
    client = await http_pool.get_openai_client(
        base_url=cfg.base_url,
        api_key=cfg.api_key,
        timeout_sec=cfg.timeout_sec,
    )
    has_content = False
    has_reasoning = False
    reasoning_chars = 0
    last_status_ts = 0.0
    last_finish_reason: str | None = None

    if on_status is not None:
        on_status({"phase": "connecting", "reasoning_chars": 0})

    try:
        stream = await client.chat.completions.create(
            model=cfg.model,
            messages=messages,
            temperature=cfg.temperature,
            max_tokens=cfg.max_tokens,
            stream=True,
        )
        async for chunk in stream:
            if not chunk.choices:
                continue
            choice = chunk.choices[0]
            delta = choice.delta
            reasoning_piece = getattr(delta, "reasoning_content", None)
            if reasoning_piece:
                has_reasoning = True
                reasoning_chars += len(reasoning_piece)
                now = time.perf_counter()
                if on_status is not None and not has_content and (
                    last_status_ts == 0.0 or (now - last_status_ts) >= 0.25
                ):
                    last_status_ts = now
                    on_status(
                        {
                            "phase": "thinking",
                            "reasoning_chars": reasoning_chars,
                        }
                    )
            if choice.finish_reason:
                last_finish_reason = choice.finish_reason
            text = getattr(delta, "content", None)
            if text:
                if not has_content and on_status is not None:
                    on_status(
                        {
                            "phase": "answering",
                            "reasoning_chars": reasoning_chars,
                        }
                    )
                has_content = True
                yield text
    except Exception as exc:
        raise RuntimeError(
            f"模型流式调用失败（{cfg.model}）: {redact_secrets(str(exc), [cfg.api_key])}"
        ) from exc

    if not has_content:
        if has_reasoning and last_finish_reason == "length":
            raise RuntimeError(
                f"模型 {cfg.model} 的思考过程耗尽了 Max Tokens（当前 {cfg.max_tokens}），"
                "未输出正文，请在「模型配置」中调大 Max Tokens。"
            )
        raise RuntimeError(
            f"模型 {cfg.model} 未返回正文内容（finish_reason={last_finish_reason}）。"
        )


async def test_llm_connection(cfg: AgentModelConfig) -> dict:
    """测试单个 Agent 所配对话模型的连通性。"""
    probe_cfg = cfg.model_copy(
        update={"max_tokens": min(cfg.max_tokens, 256), "temperature": 0.0}
    )
    reply, latency_ms = await chat_complete(
        messages=[{"role": "user", "content": "只回复 OK"}],
        cfg=probe_cfg,
    )
    return {
        "ok": True,
        "latency_ms": latency_ms,
        "model": cfg.model,
        "preview": reply[:80],
    }


async def list_compatible_models(base_url: str, api_key: str = "") -> list[dict[str, str]]:
    """从 OpenAI 兼容网关的 /models 端点拉取可用模型列表。"""
    cleaned_url = validate_http_url(base_url, "Base URL").rstrip("/")
    models_url = f"{cleaned_url}/models"
    headers: dict[str, str] = {}
    if api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"

    client = await http_pool.get_http_client(models_url, timeout_sec=10.0)
    try:
        resp = await client.get(models_url, headers=headers)
    except Exception as exc:
        raise RuntimeError(
            f"拉取模型列表失败: {redact_secrets(str(exc), [api_key])}"
        ) from exc

    if resp.status_code != 200:
        detail = redact_secrets(resp.text[:240], [api_key])
        raise RuntimeError(f"拉取模型列表失败（HTTP {resp.status_code}）: {detail}")

    payload = resp.json()
    items = payload.get("data") if isinstance(payload, dict) else []
    models: list[dict[str, str]] = []
    for item in items or []:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        models.append(
            {
                "id": str(item["id"]),
                "display_name": str(item.get("display_name") or item["id"]),
            }
        )
    return models
