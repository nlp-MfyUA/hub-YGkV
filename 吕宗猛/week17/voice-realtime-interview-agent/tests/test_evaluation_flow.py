import io
from urllib.error import HTTPError

from fastapi.testclient import TestClient

import storage.archive as storage
from agent.base import jev_client
from agent.interview_preparation import InterviewQuestionAgent
from agent.post_interview_evaluator import PostInterviewEvaluator
from models import InterviewPlan, JEVResult
from router.app import create_app


def test_transient_jev_error_retried(monkeypatch):
    replies = [HTTPError("https://test.invalid", 429, "", {}, io.BytesIO()), io.BytesIO(b'{"answers":{}}')]
    def open_next(*args, **kwargs):
        result = replies.pop(0)
        if isinstance(result, Exception):
            raise result
        return result
    monkeypatch.setattr(jev_client.urllib.request, "urlopen", open_next)
    monkeypatch.setattr(jev_client.time, "sleep", lambda _: None)
    result, error = jev_client.JEVClient(url="https://test.invalid", model="test").request(state={}, questions={}, api_key="test")
    assert not error and result.answers == {} and not replies


def test_retry_cache_force_and_short_call(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "ARCHIVE_ROOT", tmp_path)
    archive = storage.SessionArchive.create(metadata={"status": "completed"})
    archive.write_json("session_config.json", {"questions": ["技术问题"]})
    archive.write_json("transcript.json", [{"role": "user", "text": "有效作答" * 10}])
    client = TestClient(create_app())
    def evaluate(**extra):
        return client.post("/api/extract", json={"session_id": archive.id, **extra}).json()["answers"]
    calls = []
    def provider(self, **kwargs):
        calls.append(1)
        return JEVResult(available=len(calls) > 1, scores={"evidence": {"score": 75}} if len(calls) > 1 else {})
    monkeypatch.setattr(PostInterviewEvaluator, "evaluate", provider)
    assert evaluate()["overall_score"] is None
    assert archive.read_json("metadata.json")["report_available"] is False
    assert evaluate()["overall_score"] == evaluate()["overall_score"] == 75
    assert len(calls) == 2
    evaluate(force=True)
    assert len(calls) == 3
    archive.write_json("transcript.json", [{"role": "user", "text": "嗯。"}])
    assert evaluate(force=True)["insufficient_interview"]
    assert len(calls) == 3


def test_image_inputs_reach_voice_and_archive(tmp_path, monkeypatch):
    import service.session_creation as creation
    monkeypatch.setattr(storage, "ARCHIVE_ROOT", tmp_path)
    question = {"question": "验证方法？", "focus": "测试", "category": "technical", "expected_points": ["PRIVATE"]}
    plan = InterviewPlan(role_title="岗位", role_summary="摘要", questions=[question], evaluation_criteria=["准确"],
                         extracted_job_description="负责接口测试", extracted_resume_text="维护过测试框架", domain_terms=["FastAPI"])
    monkeypatch.setattr(InterviewQuestionAgent, "generate_plan", lambda *a, **kw: plan)
    image = {"filename": "sample.png", "mime_type": "image/png", "content_base64": "eA=="}
    client = TestClient(create_app())
    result = client.post("/api/prepare", json={"job_screenshots":[image], "resume_images":[image],
                         "technical_question_count":1, "nontechnical_question_count":0}).json()
    archive = storage.SessionArchive(result["preparation_id"])
    assert archive.read_text("resume.txt") == plan.extracted_resume_text
    seen = []
    def create(config):
        seen.append(config)
        return archive
    monkeypatch.setattr(creation.STATE, "create", create)
    response = client.post("/api/session", json={"archive_id":archive.id, "api_key":"dummy", "topic":"摘要", "questions":[question]})
    assert response.status_code == 200
    assert plan.extracted_resume_text in seen[0].instructions and plan.extracted_job_description in seen[0].instructions
    assert "PRIVATE" not in seen[0].instructions
    assert archive.read_json("session_config.json")["domain_terms"] == ["FastAPI"]
