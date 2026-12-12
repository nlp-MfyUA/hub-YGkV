"""Headless Chrome/Chromium acceptance test with synthetic material and local providers.

Set VOICE_BROWSER_EXECUTABLE to a Chromium executable, or install Playwright Chromium.
"""
import base64
import json
import os
import socket
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
import uvicorn
from websockets.sync.client import connect
from websockets.sync.server import serve

playwright = pytest.importorskip("playwright.sync_api")
from agent.base.jev_client import JEVClient
from agent.base.llm_client import LLMClient
import api.doubao as doubao
from models import InterviewPlan, JEVResponse
from router.app import create_app
import storage.archive as storage


ANSWER = "我先为接口定义输入边界和超时策略，然后使用集成测试核对请求与响应，再依据服务指标验证效果。"
WHITEBOARD = "SELECT COUNT(*) FROM interview_events GROUP BY session_id"
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jF5kAAAAASUVORK5CYII=")


@contextmanager
def local_app():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(create_app(), log_level="error", access_log=False))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(200):
                if server.started:
                    break
                time.sleep(.025)
            assert server.started
            yield f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            thread.join(5)


def install_providers(monkeypatch):
    monkeypatch.setenv("DOUBAO_API_KEY", "test-doubao")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-jev")
    monkeypatch.setenv("ACCESS_SIGN", "test-browser")
    monkeypatch.setattr(doubao, "UPSTREAM_MODEL", "speech-test")
    monkeypatch.setattr(doubao, "DEFAULT_VOICE", "test-voice")

    def structured(self, *, output_type, **kwargs):
        if output_type is InterviewPlan:
            assert any(item["type"] == "input_image" for item in kwargs["input_content"])
            return InterviewPlan(role_title="接口工程师", role_summary="设计接口", extracted_resume_text="合成候选人维护接口",
                extracted_job_description="接口设计", domain_terms=["FastAPI"], evaluation_criteria=["接口验证"],
                questions=[{"question": f"如何验证接口 {n}？", "category":"technical", "focus":"测试",
                            "expected_points":["PRIVATE-POINT"]} for n in range(5)])
        payload = json.loads(kwargs["prompt"])
        return output_type(executive_summary="补充失败场景", role_gaps=[], strengths=["验证意识"], improvements=["量化结果"],
            question_coaching=[{"question_index":i, "evidence_quote":ANSWER, "strengths":[], "missing_points":[],
                                "better_answer_framework":"说明输入和验证过程"} for i in range(1, len(payload["JEV终评"]["question_results"])+1)],
            action_plan=[], communication_habits=[], caveat="练习建议")
    monkeypatch.setattr(LLMClient, "run_structured", structured)
    def jev(self, *, state, questions, api_key):
        transcript = state.transcript if hasattr(state, "transcript") else state["transcript"]
        covered = sum((t.role if hasattr(t, "role") else t["role"]) == "user" for t in transcript)
        answers = {}
        for key, item in questions.items():
            if item.type == "score":
                answers[key] = {"type": "score", "score": 3}
            else:
                status = "not_asked" if int(key[1:]) > covered else ("partial" if key == "q1" else "answered")
                answers[key] = {"type": "choice", "choice": status}
        return JEVResponse(model="local-jev", answers=answers), ""
    monkeypatch.setattr(JEVClient, "request", jev)


def test_browser_full_interview(monkeypatch):
    with playwright.sync_playwright() as pw:
        binary = os.getenv("VOICE_BROWSER_EXECUTABLE") or pw.chromium.executable_path
        if not Path(binary).is_file():
            pytest.skip("set VOICE_BROWSER_EXECUTABLE or run playwright install chromium")
        install_providers(monkeypatch)
        frames = []
        upstream_errors = []
        def upstream(ws):
            try:
                announced = False
                assert ws.request.headers["X-Api-Key"] == "test-doubao"
                for raw in ws:
                    event = json.loads(raw)
                    kind = event["type"]
                    if kind == "session.create":
                        assert "PRIVATE-POINT" not in event["session"]["instructions"]
                        assert "合成候选人" in event["session"]["instructions"]
                        ws.send(json.dumps({"type":"session.created"}))
                    elif kind == "input_audio_buffer.append":
                        frames.append(len(base64.b64decode(event["audio"])))
                        if not announced:
                            announced = True
                            ws.send(json.dumps({"type":"conversation.item.input_audio_transcription.completed", "transcript":ANSWER}))
                    elif kind == "response.create":
                        ws.send(json.dumps({"type":"response.output_text.done", "text":"收到补充。"}))
                        ws.send(json.dumps({"type":"response.done", "response":{"usage":{"total_tokens":7}}}))
                    elif kind == "session.close":
                        ws.send(json.dumps({"type":"session.closed"}))
                        return
            except Exception as exc:
                upstream_errors.append(repr(exc))
                raise

        with TemporaryDirectory() as temp, serve(upstream, "127.0.0.1", 0) as provider:
            monkeypatch.setattr(storage, "ARCHIVE_ROOT", Path(temp))
            provider_port = provider.socket.getsockname()[1]
            monkeypatch.setattr(doubao, "connect", lambda _, **kw: connect(f"ws://127.0.0.1:{provider_port}", proxy=None, **kw))
            transport_thread = threading.Thread(target=provider.serve_forever, daemon=True)
            transport_thread.start()
            with local_app() as url:
                browser = pw.chromium.launch(executable_path=binary, headless=True,
                    args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", "--autoplay-policy=no-user-gesture-required"])
                try:
                    context = browser.new_context(permissions=["microphone"], viewport={"width":1440, "height":960})
                    page = context.new_page()
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.set_default_timeout(10000)
                    page.add_init_script("""window.testUplinks = [];
                        window.WebSocket = class extends WebSocket {
                            constructor(url, ...args) { super(url, ...args); if (String(url).includes("/api/audio/ws")) testUplinks.push(this); }
                        };
                        const gum = navigator.mediaDevices?.getUserMedia.bind(navigator.mediaDevices);
                        let deny = true;
                        if (gum) navigator.mediaDevices.getUserMedia = (...args) => {
                            if (deny) { deny = false; return Promise.reject(new DOMException("test","NotAllowedError")); }
                            return gum(...args);
                        };""")
                    page.goto(url + "/?sign=test-browser")
                    for field in ["jobInfoFiles", "resumeFile"]:
                        page.locator("#" + field).set_input_files({"name":"synthetic.png", "mimeType":"image/png", "buffer":PNG})
                    page.locator("#technicalQuestionCount").fill("5")
                    page.locator("#nontechnicalQuestionCount").fill("0")
                    page.locator("#interviewStyle").select_option("tech_deep")
                    page.locator("#prepareBtn").click()
                    page.locator("#planSection").wait_for()
                    assert page.locator(".plan-question").count() == 5
                    page.locator("#addQuestion").click()
                    page.locator(".remove-question").last.click()
                    page.locator(".plan-question").first.fill("如何验证并发接口？")
                    page.locator(".plan-focus-editor").first.fill("并发验证")
                    page.locator("#blindMode").check()
                    assert not page.locator(".plan-question").first.is_visible()
                    assert not page.locator("#recordConsent").is_checked()
                    page.locator("#recordConsent").check()
                    page.locator("#connectBtn").click()
                    page.wait_for_function("document.querySelector('#recordHint').textContent.includes('权限被拒绝')")
                    page.locator("#recordBtn").click()
                    page.wait_for_function("document.querySelector('#coverageCount').textContent.includes('1 / 5')")
                    assert not page.locator("#showLiveScores").is_checked()
                    page.locator("#showLiveScores").check()
                    assert "暂定 75" in page.locator("#liveQuestions").inner_text()
                    page.evaluate("testUplinks[0].close(1000, 'reconnect test')")
                    page.wait_for_function("testUplinks.length === 2 && testUplinks[1].readyState === WebSocket.OPEN")
                    page.locator("#pauseCall").click()
                    page.wait_for_function("document.querySelector('#pauseCall').textContent.includes('恢复')")
                    remaining = page.locator("#remainingTime").inner_text()
                    page.wait_for_timeout(20200)
                    assert page.locator("#remainingTime").inner_text() == remaining
                    page.locator("#pauseCall").click()
                    page.locator(".session-tools summary").click()
                    page.locator("#supplement").fill(WHITEBOARD)
                    page.locator("#sendSupplement").click()
                    page.get_by_text(WHITEBOARD, exact=True).first.wait_for()
                    for covered in range(2, 6):
                        page.wait_for_function("n => document.querySelector('#coverageCount').textContent.includes(n + ' / 5')", arg=covered)
                        if covered < 5:
                            page.locator("#supplement").fill(f"第 {covered+1} 题补充：我用自动化回归测试覆盖失败重试、并发写入和断线恢复。")
                            page.locator("#sendSupplement").click()
                    page.locator("#callCloseBtn").click()
                    page.get_by_role("heading", name="岗位备战建议", exact=True).wait_for()
                    assert "75" in page.locator(".final-score").inner_text()
                    archive = storage.SessionArchive(storage.list_archives()[0]["session_id"])
                    assert archive.read_json("metadata.json")["usage"]["total_tokens"] == 4 * 7
                    saved_question = archive.read_json("session_config.json")["questions"][0]
                    assert saved_question["question"] == "如何验证并发接口？" and saved_question["focus"] == "并发验证"
                    assert archive.read_jsonl("live_evaluations.jsonl")
                    assert WHITEBOARD in archive.read_text("summary.md")
                    assert len(archive.read_file("candidate_audio.webm")) > 100
                    assert not errors and not upstream_errors and frames and set(frames) == {640}
                    page.locator("#historyBtn").click()
                    page.locator(".history-record audio").wait_for()
                    assert page.locator(".history-record audio").evaluate("""async audio => {
                        await audio.play(); const playing = !audio.paused; audio.pause(); return playing;
                    }""")
                    page.get_by_role("button", name="以此方案再练一次").click()
                    assert page.locator("#interviewStyle").input_value() == "tech_deep"
                    page.locator("#connectBtn").click()
                    page.wait_for_function("document.querySelector('#coverageCount').textContent.includes('1 / 5') && !document.querySelector('#liveProgress').hidden")
                    page.locator("#callCloseBtn").click()
                    page.get_by_role("heading", name="岗位备战建议", exact=True).wait_for()
                    other = [storage.SessionArchive(row["session_id"]) for row in storage.list_archives() if row["session_id"] != archive.id]
                    assert len(other) == 1 and "candidate_audio.webm" not in other[0].list_files()
                    page.locator("#historyBtn").click()
                    page.locator("#historyQuery").fill("接口")
                    page.locator("#historyStatus").select_option("completed")
                    page.locator(".trend-values").wait_for()
                    assert page.locator(".trend-values tbody tr").count() == 2
                    page.get_by_role("button", name="重新评估 JEV").click()
                    page.locator("#historyDetail").get_by_role("button", name="重新生成建议").click()
                    page.locator("#historyDetail").get_by_role("heading", name="岗位备战建议", exact=True).wait_for()
                    page.locator("#historyDetail .drill-controls summary").click()
                    page.locator("#historyDetail .drill-controls button").click()
                    page.wait_for_function("document.querySelector('#coverageCount').textContent.includes('1 / 1') && !document.querySelector('#liveProgress').hidden")
                    page.locator("#callCloseBtn").click()
                    page.get_by_role("heading", name="岗位备战建议", exact=True).wait_for()
                    page.locator("#historyBtn").click()
                    page.once("dialog", lambda dialog: dialog.accept())
                    page.get_by_role("button", name="移入回收站").click()
                    page.wait_for_function("document.querySelectorAll('#historyList .history-item').length === 2")
                    assert len(list((Path(temp) / ".trash").iterdir())) == 1
                    assert not errors and not upstream_errors
                finally:
                    browser.close()
