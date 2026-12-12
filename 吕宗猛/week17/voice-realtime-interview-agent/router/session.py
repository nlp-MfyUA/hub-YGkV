"""FastAPI routes for realtime voice sessions and their SSE event stream."""
import json
import asyncio
import time

from anyio import CancelScope

from fastapi import APIRouter, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from agent.realtime_interviewer_prompt import SILENCE_GOODBYE_TEXT, SILENCE_NUDGE_TEXT, TIMEOUT_GOODBYE_TEXT
from models import (
    APIResponse,
    AudioRequest,
    CloseSessionRequest,
    CreateVoiceSessionRequest,
    CreateVoiceSessionResponse,
    MuteRequest,
    PromptRequest,
    PromptResponse,
    SessionRequest,
    TextRequest,
)
from config import valid_sign
from service.session import STATE
from service.session_creation import create_voice_session

from .dependencies import active_session


router = APIRouter()
PROMPT_TEXTS = {
    "nudge": SILENCE_NUDGE_TEXT,
    "goodbye": SILENCE_GOODBYE_TEXT,
    "timeout": TIMEOUT_GOODBYE_TEXT,
}
AUDIO_FRAME_BYTES = 640


@router.post("/session", response_model=CreateVoiceSessionResponse)
def create_session(payload: CreateVoiceSessionRequest):
    return create_voice_session(payload)


@router.post("/audio", response_model=APIResponse)
def send_audio(payload: AudioRequest):
    active_session(payload.session_id).send_audio(payload.audio)
    return APIResponse()


@router.websocket("/audio/ws")
async def audio_uplink(websocket: WebSocket, session_id: str = Query(min_length=1)):
    """Receive ordered binary PCM frames and control messages for one live session."""
    if not valid_sign(websocket.cookies.get("_sign")):
        await websocket.close(code=4403)
        return
    await websocket.accept()
    session = STATE.get(session_id)
    if session is None or session.closed.is_set():
        await websocket.close(code=4404, reason="session not found")
        return

    try:
        token = session.attach_uplink()
    except ValueError:
        await websocket.close(code=4404)
        return
    try:
        while True:
            message = await websocket.receive()
            if not session.has_uplink(token):
                await websocket.close(code=1000)
                break
            if message["type"] == "websocket.disconnect":
                break

            audio_frame = message.get("bytes")
            if audio_frame is not None:
                if len(audio_frame) != AUDIO_FRAME_BYTES:
                    await websocket.send_json({
                        "type": "error",
                        "message": f"PCM frame must be {AUDIO_FRAME_BYTES} bytes",
                    })
                    await websocket.close(code=1003, reason="invalid PCM frame size")
                    break
                await run_in_threadpool(session.send_audio_bytes, audio_frame)
                continue

            raw_command = message.get("text")
            if raw_command is None:
                continue
            command = {}
            try:
                command = json.loads(raw_command)
                command_type = command.get("type")
                if command_type == "flush":
                    pass
                elif command_type == "audio_commit":
                    await run_in_threadpool(session.commit_audio)
                elif command_type == "pause":
                    paused = command.get("paused")
                    if not isinstance(paused, bool):
                        raise ValueError("参数 paused 必须是布尔值")
                    await run_in_threadpool(session.set_paused, paused)
                elif command_type == "mute":
                    muted = command.get("muted")
                    if not isinstance(muted, bool):
                        raise ValueError("mute command requires a boolean muted value")
                    await run_in_threadpool(session.set_muted, muted)
                else:
                    raise ValueError("unsupported audio WebSocket command")
                await websocket.send_json({
                    "type": "ack",
                    "request_id": str(command.get("request_id") or ""),
                })
            except (json.JSONDecodeError, AttributeError, TypeError, ValueError) as exc:
                await websocket.send_json({
                    "type": "error",
                    "request_id": str(command.get("request_id") or "") if isinstance(command, dict) else "",
                    "message": str(exc) or "invalid audio WebSocket command",
                })
    except WebSocketDisconnect:
        pass
    except Exception:
        try:
            await websocket.send_json({"type": "error", "message": "音频转发失败"})
            await websocket.close(code=1011, reason="audio forwarding failed")
        except (RuntimeError, WebSocketDisconnect):
            pass
    finally:
        session.detach_uplink(token)


@router.post("/audio_commit", response_model=APIResponse)
def commit_audio(payload: SessionRequest):
    active_session(payload.session_id).commit_audio()
    return APIResponse()


@router.post("/mute", response_model=APIResponse)
def mute(payload: MuteRequest):
    active_session(payload.session_id).set_muted(payload.muted)
    return APIResponse()


@router.post("/text", response_model=APIResponse)
def send_text(payload: TextRequest):
    text = payload.text.strip()
    if not text:
        raise ValueError("text is required")
    active_session(payload.session_id).send_text(text)
    return APIResponse()


@router.post("/prompt", response_model=PromptResponse)
def prompt(payload: PromptRequest):
    text = PROMPT_TEXTS[payload.kind]
    active_session(payload.session_id).speak(text)
    return PromptResponse(text=text)


@router.post("/close", response_model=APIResponse)
def close_session(payload: CloseSessionRequest):
    STATE.close(payload.session_id, payload.reason)
    return APIResponse()


@router.get("/events")
async def events(session_id: str = Query(min_length=1)):
    session = STATE.get_for_events(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="session not found")

    async def event_stream():
        terminal_sent = False
        try:
            while True:
                try:
                    event = await asyncio.wait_for(session.events.get(), timeout=5)
                except asyncio.TimeoutError:
                    event = {"type": "local.ping", "ts": time.time()}
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                if event.get("type") == "local.closed":
                    terminal_sent = True
                    STATE.release(session.id, session)
                    return
        finally:
            if not terminal_sent and not session.closed.is_set():
                with CancelScope(shield=True):
                    await run_in_threadpool(session.close, "sse_disconnect")

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
