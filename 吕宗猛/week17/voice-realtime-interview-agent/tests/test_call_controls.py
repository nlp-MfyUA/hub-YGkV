import threading
from types import SimpleNamespace

from agent.realtime_interviewer import RealtimeInterviewerAgent
from models import CreateVoiceSessionRequest
from service.session_creation import create_voice_session
import service.session_creation as creation
import storage.archive as storage


class Transport:
    def __init__(self):
        self.actions = []
        self.interrupted = threading.Event()
    def set_muted(self, value): self.actions.append(("mute", value))
    def send_text(self, text): self.actions.append(("text", text))
    def append_audio_bytes(self, data): self.actions.append(("audio", data))
    def close_session(self): self.actions.append(("close",))
    def close(self): self.interrupted.set()


def test_pause_reconnect_text_and_forced_close(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "ARCHIVE_ROOT", tmp_path)
    archive = storage.SessionArchive.create()
    session = RealtimeInterviewerAgent({"api_key": "test"}, archive=archive)
    session.client = Transport()
    session.ready.set()
    token = session.attach_uplink()
    session.detach_uplink(token)
    assert session._disconnect_timer is not None
    assert session.attach_uplink() is not token
    assert session._disconnect_timer is None
    session.set_paused(True)
    before = session.active_seconds()
    session.send_audio_bytes(bytes(640))
    assert before == session.active_seconds()
    assert session.client.actions == [("mute", True)]
    session.set_paused(False)
    session.send_text("SELECT 1")
    assert archive.read_json("transcript.json")[-1]["text"] == "SELECT 1"
    session.close()
    assert session.client.interrupted.wait(2.5)


def test_reuse_clones_only_preparation(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "ARCHIVE_ROOT", tmp_path)
    original = storage.SessionArchive.create(metadata={"status": "completed"})
    original.write_json("report.json", {"overall_score": 75})
    original.write_text("resume.txt", "项目经验")
    original.write_bytes("resume_original.txt", b"source")
    monkeypatch.setattr(creation.STATE, "create", lambda config: SimpleNamespace(id=config.archive_id))
    req = CreateVoiceSessionRequest(archive_id=original.id, api_key="dummy", questions=["测试？"], interview_style="system_design")
    new = storage.SessionArchive(create_voice_session(req).session_id)
    assert new.id != original.id and new.read_file("resume_original.txt") == b"source"
    assert new.read_json("metadata.json")["source_plan_id"] == original.id
    assert new.read_json("session_config.json")["interview_style"] == "system_design"
    assert new.read_json("report.json") is None
    assert original.read_json("report.json")["overall_score"] == 75
