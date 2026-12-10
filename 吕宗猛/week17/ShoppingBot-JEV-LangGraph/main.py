"""ShoppingBot-JEV-LangGraph 服务入口：静态页面 + 两阶段对话 API + 5 模型热配置与测活。"""

from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError, field_validator

from config_store import (
    ResetScope,
    apply_agent_patch,
    apply_jev_patch,
    config_store,
)
from core.http_pool import http_pool
from core.jev_client import test_jev_connection
from core.llm_client import list_compatible_models, test_llm_connection
from graph import run_chat_once, stream_chat_events
from schemas import (
    AgentConfigPatch,
    AppConfigPatch,
    CATEGORY_KEYS,
    CategoryKey,
    ConfigRole,
    JevConfigPatch,
    redact_secrets,
)

BASE_DIR = Path(__file__).resolve().parent
WEB_DIR = BASE_DIR / "web"

MAX_HISTORY_ITEMS = 40


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield
    await http_pool.close_all()


app = FastAPI(
    title="ShoppingBot · JEV Two-Stage Decision Router",
    version="2.0.0",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=4000)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    history: list[ChatMessage] = Field(default_factory=list, max_length=MAX_HISTORY_ITEMS)

    @field_validator("message")
    @classmethod
    def _strip_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("提问内容不能为空白")
        return cleaned


class ResetConfigRequest(BaseModel):
    scope: ResetScope = "all"


class TestConnectionRequest(BaseModel):
    jev: JevConfigPatch | None = None
    agent: AgentConfigPatch | None = None


class FetchModelsRequest(BaseModel):
    role: CategoryKey
    base_url: str | None = None
    api_key: str | None = None
    clear_api_key: bool = False


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


@app.get("/api/health")
async def health() -> dict:
    cfg = config_store.get()
    return {
        "status": "ok",
        "jev_model": cfg.jev.model,
        "jev_configured": bool(cfg.jev.api_key),
        "agents": {cat: cfg.agents[cat].model for cat in CATEGORY_KEYS},
    }


@app.get("/api/config")
async def get_config() -> dict:
    return config_store.get_public()


@app.put("/api/config")
async def update_config(patch: AppConfigPatch) -> dict:
    try:
        config_store.update(patch)
    except (ValidationError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "ok": True,
        "config": config_store.get_public(),
    }


@app.post("/api/config/reset")
async def reset_config(req: ResetConfigRequest) -> dict:
    config_store.reset(req.scope)
    return {
        "ok": True,
        "scope": req.scope,
        "config": config_store.get_public(),
    }


@app.post("/api/config/test/{role}")
async def test_role_connection(
    role: ConfigRole,
    body: TestConnectionRequest | None = None,
) -> dict:
    """支持在保存前直接测试前端表单的草稿参数。"""
    current = config_store.get()
    secrets = current.all_secrets()
    try:
        if role == "jev":
            candidate = apply_jev_patch(current.jev, body.jev if body else None)
            secrets.append(candidate.api_key)
            return await test_jev_connection(candidate)
        candidate = apply_agent_patch(
            current.get_agent_config(role),
            body.agent if body else None,
        )
        secrets.append(candidate.api_key)
        return await test_llm_connection(candidate)
    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail=redact_secrets(str(exc), secrets),
        ) from exc


@app.post("/api/config/models")
async def fetch_gateway_models(req: FetchModelsRequest) -> dict:
    """从指定 OpenAI 兼容网关拉取模型列表，便于配置页快速切换。"""
    current = config_store.get()
    base_cfg = current.get_agent_config(req.role)
    merged = apply_agent_patch(
        base_cfg,
        AgentConfigPatch(
            base_url=req.base_url,
            api_key=req.api_key,
            clear_api_key=req.clear_api_key,
        ),
    )
    try:
        models = await list_compatible_models(merged.base_url, merged.api_key)
        return {"ok": True, "models": models}
    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail=redact_secrets(str(exc), [merged.api_key]),
        ) from exc


@app.post("/api/chat")
async def chat_sync(req: ChatRequest) -> dict:
    cfg = config_store.get()
    history = [m.model_dump() for m in req.history]
    try:
        return await run_chat_once(req.message, history, cfg)
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=redact_secrets(str(exc), cfg.all_secrets()),
        ) from exc


def _format_sse(event: str, data: dict) -> str:
    payload = json.dumps(data, ensure_ascii=False)
    return f"event: {event}\ndata: {payload}\n\n"


@app.post("/api/chat/stream")
async def chat_stream_endpoint(req: ChatRequest) -> StreamingResponse:
    cfg = config_store.get()
    history = [m.model_dump() for m in req.history]
    secrets = cfg.all_secrets()

    async def event_generator():
        try:
            async for item in stream_chat_events(req.message, history, cfg):
                yield _format_sse(item["event"], item["data"])
        except Exception as exc:
            yield _format_sse(
                "error",
                {"message": redact_secrets(str(exc), secrets)},
            )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


if __name__ == "__main__":
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8617"))
    uvicorn.run(app, host=host, port=port, log_level="info")
