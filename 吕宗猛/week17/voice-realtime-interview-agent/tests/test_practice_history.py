import pytest
from fastapi.testclient import TestClient

from router.app import create_app
import storage.archive as storage


@pytest.fixture
def practice(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "ARCHIVE_ROOT", tmp_path)
    client = TestClient(create_app())
    source = storage.SessionArchive.create(metadata={"title":"测试开发", "status":"completed"})
    source.write_json("plan.json", {"role_title":"测试开发", "role_summary":"测试", "evaluation_criteria":["验证"],
                      "domain_terms":["FastAPI"], "questions":[{"question":f"问题{i}", "category":"technical",
                      "focus":"验证", "expected_points":["边界"]} for i in (1, 2)]})
    source.write_text("resume.txt", "测试简历")
    source.write_json("report.json", {"overall_score":75, "dimension_scores":[{"dimension":"专业能力","score":75}],
                      "question_results":[{"question":"问题1","status":"answered","score":90},
                                          {"question":"问题2","status":"partial","score":40}]})
    return client, source


def test_drill_trend_filter_and_trash(practice):
    client, source = practice
    req = {"source_session_id":source.id}
    assert client.post("/api/prepare/drill", json={**req, "question_indices":[3]}).status_code == 400
    data = client.post("/voice-interview/api/prepare/drill", json=req).json()
    clone = storage.SessionArchive(data["preparation_id"])
    assert [q["question"] for q in data["plan"]["questions"]] == ["问题2"]
    assert clone.read_json("metadata.json")["parent_session_id"] == source.id
    assert clone.read_text("resume.txt") == "测试简历" and clone.read_json("plan.json")["domain_terms"] == ["FastAPI"]
    assert not clone.read_json("report.json")
    clone.update_metadata(status="completed")
    clone.write_json("report.json", {"overall_score":80, "dimension_scores":[{"dimension":"专业能力","score":80}]})
    response = client.get("/api/history", params={"q":"开发", "status":"completed"}).json()
    assert len(response["items"]) == 2
    trends = client.get(f"/api/history/{source.id}/trend").json()["items"]
    assert {r["dimensions"]["专业能力"] for r in trends} == {75, 80}
    assert client.delete(f"/api/history/{clone.id}").status_code == 200
    assert client.get(f"/api/history/{clone.id}").status_code == 404
    assert (storage.ARCHIVE_ROOT / ".trash" / clone.id / "report.json").is_file()
    assert len(client.get("/api/history").json()["items"]) == 1


def test_audio_consent_and_playback(practice):
    client, source = practice
    url = f"/api/history/{source.id}/audio"
    assert client.get(url).status_code == 404
    sample = bytes.fromhex("1a45dfa3") + b"test"
    headers = {"content-type":"audio/webm"}
    assert client.post(url, content=sample, headers=headers).status_code == 403
    source.write_json("session_config.json", {"record_audio":True})
    assert client.post(url, content=b"bad", headers=headers).status_code == 400
    assert client.post(url, content=sample, headers=headers).status_code == 200
    assert client.get(url).content == sample
    assert client.get(url, headers={"Range":"bytes=0-3"}).status_code == 206
    source.update_metadata(status="active")
    assert client.delete(f"/api/history/{source.id}").status_code == 400
