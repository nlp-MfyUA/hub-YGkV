import threading

from fastapi.testclient import TestClient
import pytest

from agent.base.llm_client import LLMClient
from agent.live_evaluator import LiveEvaluationWorker
from agent.post_interview_advisor import PostInterviewAdvisor
from models import DuplexSessionConfig, InterviewEvaluationReport, InterviewTranscriptEntry, JEVResponse
from router.app import create_app
import storage.archive as storage


def test_live_worker_coalesces_and_only_scores_updated_question():
    started, release, published = threading.Event(), threading.Event(), threading.Event()
    calls, events = [], []
    class Provider:
        def request(self, *, questions, state, api_key):
            keys = list(questions)
            calls.append(keys)
            if len(calls) == 1:
                started.set()
                assert release.wait(2)
            return JEVResponse(answers={k: ({"type": "score", "score": 3} if q.type == "score" else
                               {"type": "choice", "choice": "answered" if k == "q1" else "not_asked"})
                               for k, q in questions.items()}), ""
    def publish(data):
        events.append(data)
        published.set()
    config = DuplexSessionConfig(api_key="test", questions=["系统设计？", "数据验证？"])
    worker = LiveEvaluationWorker(config, publish, client=Provider(), api_key="dummy", interval=0.01)
    snapshot = [{"role":"user", "text":"这段完整候选人回答用于验证盘中打分的实时进度"}]
    worker.submit([{"role":"user", "text":"嗯"}])
    assert worker.thread is None
    worker.submit(snapshot)
    try:
        assert started.wait(2)
        for _ in range(10):
            worker.submit(snapshot)
        release.set()
        assert published.wait(2)
        assert events[0]["covered_count"] == 1
        assert events[0]["provisional_scores"] == {"q1": 75}
        assert calls[:2] == [["q1", "q2"], ["q1"]]
    finally:
        worker.stop()
        release.set()
        worker.thread.join(2)
    assert not worker.thread.is_alive()


def coaching():
    return dict(executive_summary="可补充测试证据", role_gaps=[dict(jd_requirement="接口设计", current_gap="补充边界", priority="high")],
                strengths=["明确问题"], improvements=["交代验证"], question_coaching=[dict(question_index=1,
                evidence_quote="我验证了接口", strengths=[], missing_points=["边界"], better_answer_framework="先谈接口再谈验证")],
                action_plan=[dict(horizon="short_term_1_3d", title="测试", action="补一份用例")], communication_habits=[], caveat="仅用于练习")


def test_advice_does_not_change_scores_and_survives_cached_extract(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "ARCHIVE_ROOT", tmp_path)
    archive = storage.SessionArchive.create(metadata={"status":"completed"})
    archive.write_text("job_description.txt", "负责接口设计")
    archive.write_json("session_config.json", {"questions":["如何设计？"]})
    archive.write_json("transcript.json", [{"role":"user", "text":"我验证了接口"}])
    archive.write_json("report.json", {"overall_score":75, "question_results":[{"question":"如何设计？","score":75}],
                       "jev":{"available":True, "scores":{"evidence":{"score":75}}}})
    before = archive.read_file("report.json")
    calls = []
    def generate(self, **kw):
        calls.append(1)
        return coaching()
    monkeypatch.setattr(LLMClient, "run_structured", generate)
    client = TestClient(create_app())
    for _ in range(2):
        assert client.post("/api/advice", json={"session_id":archive.id}).json()["advice"]["strengths"]
    assert len(calls) == 1 and archive.read_file("report.json") == before
    assert client.post("/api/extract", json={"session_id":archive.id}).status_code == 200
    assert "岗位备战建议" in archive.read_text("summary.md")
    assert client.get("/api/history/"+archive.id).json()["advice"]["question_coaching"]
    archive.write_json("report.json", {"insufficient_interview":True, "notice":"有效作答不足", "revision":"new"})
    assert client.get("/api/history/"+archive.id).json()["advice"] is None
    assert client.get("/api/history/"+archive.id+"/file?name=advice.json").status_code == 404
    assert client.post("/api/advice", json={"session_id":archive.id}).json()["advice"] is None
    assert len(calls) == 1


def test_advice_rejects_invented_quote():
    class Client:
        def run_structured(self, **kw):
            data = coaching()
            data["question_coaching"][0]["evidence_quote"] = "虚构经历"
            return data
    with pytest.raises(ValueError, match="原话"):
        PostInterviewAdvisor(Client()).generate(job_description="接口设计", resume="", plan={},
                transcript=[InterviewTranscriptEntry(role="user", text="我验证了接口")],
                report=InterviewEvaluationReport(question_results=[{"question":"如何设计？"}]))
