"""Doubao Seeduplex WebSocket transport and outbound protocol adapter."""
import base64
import json
from websockets.sync.client import connect
import uuid

from config import DEFAULT_VOICE, UPSTREAM_HOST, UPSTREAM_MODEL, UPSTREAM_PATH
from models import (
    ConversationItemCreateEvent,
    DuplexSessionConfig,
    DuplexSessionCreateEvent,
    InputAudioAppendEvent,
    InputAudioCommitEvent,
    InputAudioMuteEvent,
    InputTextContent,
    RealtimeAudioConfig,
    RealtimeAudioFormat,
    RealtimeAudioInput,
    RealtimeAudioOutput,
    RealtimeSessionConfig,
    ResponseCreateEvent,
    SessionCloseEvent,
    SpeechTextCommitEvent,
    UpstreamClientEvent,
    UserConversationMessage,
)


class WebSocketError(RuntimeError):
    pass


class DoubaoSeeduplexClient:
    """Translate interview actions to the Seeduplex WebSocket protocol."""

    def __init__(self, *, api_key: str, connect_id: str):
        self._headers = {"X-Api-Key": api_key, "X-Api-Connect-Id": connect_id}
        self.transport = None

    def connect(self):
        self.transport = connect(f"wss://{UPSTREAM_HOST}{UPSTREAM_PATH}",
                                 additional_headers=self._headers, open_timeout=20,
                                 close_timeout=1.5, max_size=8 * 1024 * 1024)

    def response_header(self, name):
        return self.transport.response.headers.get(name, "")

    def receive_event(self):
        raw = self.transport.recv()
        try:
            return json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError):
            return {"type": "local.unparsed"}

    @staticmethod
    def session_create_event(config: DuplexSessionConfig, *, instructions: str):
        voice = config.voice or DEFAULT_VOICE
        speed = max(-50, min(100, config.speed))
        loudness = max(-50, min(100, config.loudness))
        session = RealtimeSessionConfig(
            model=UPSTREAM_MODEL,
            instructions=instructions,
            audio=RealtimeAudioConfig(
                input=RealtimeAudioInput(format=RealtimeAudioFormat(type="pcm", sample_rate=16000)),
                output=RealtimeAudioOutput(
                    format=RealtimeAudioFormat(type="ogg_opus", sample_rate=24000),
                    voice=voice,
                    speed=speed,
                    loudness=loudness,
                ),
            ),
        )
        dialog_id = str(config.dialog_id or "").strip()
        if dialog_id and not any(ch.isspace() for ch in dialog_id):
            session = session.model_copy(update={"id": dialog_id})
        return DuplexSessionCreateEvent(session=session)

    def send_event(self, event: UpstreamClientEvent):
        if self.transport is None:
            raise WebSocketError("session not connected")
        self.transport.send(event.model_dump_json(exclude_none=True))

    def append_audio(self, audio_b64: str):
        self.send_event(InputAudioAppendEvent(audio=audio_b64, event_id=uuid.uuid4().hex))

    def append_audio_bytes(self, audio: bytes):
        """Encode one binary PCM frame for the upstream JSON protocol."""
        self.append_audio(base64.b64encode(audio).decode("ascii"))

    def commit_audio(self):
        self.send_event(InputAudioCommitEvent(event_id=uuid.uuid4().hex))

    def set_muted(self, muted: bool):
        event_type = "input_audio_mute.commit" if muted else "input_audio_unmute.commit"
        self.send_event(InputAudioMuteEvent(type=event_type, event_id=uuid.uuid4().hex))

    def speak(self, text: str):
        self.send_event(SpeechTextCommitEvent(text=text, event_id=uuid.uuid4().hex))

    def send_text(self, text: str):
        self.send_event(ConversationItemCreateEvent(
            item=UserConversationMessage(content=[InputTextContent(text=text)]),
            event_id=uuid.uuid4().hex,
        ))
        self.send_event(ResponseCreateEvent(event_id=uuid.uuid4().hex))

    def close_session(self):
        self.send_event(SessionCloseEvent(event_id=uuid.uuid4().hex))

    def close(self):
        if self.transport is not None:
            self.transport.close()
