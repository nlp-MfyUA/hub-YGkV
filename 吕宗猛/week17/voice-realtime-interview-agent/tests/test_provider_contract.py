"""Exercise the actual Agents SDK response parser against a loopback HTTP provider."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from agent.base.llm_client import LLMClient
from models import InterviewPlan


def test_structured_output_over_http(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "localhost,127.0.0.1")
    observed = []
    plan = InterviewPlan(role_title="测试岗位", role_summary="接口测试", questions=[], evaluation_criteria=["验证"])
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            observed.append((self.path, body.get("model")))
            if self.path.endswith("/responses"):
                reply = {"id":"resp_test", "object":"response", "created_at":1, "model":"fixture", "status":"completed",
                         "output":[{"id":"msg_test", "type":"message", "role":"assistant", "status":"completed",
                         "content":[{"type":"output_text", "text":plan.model_dump_json(), "annotations":[]}]}]}
            else:
                reply = {"id":"chat_test", "object":"chat.completion", "created":1, "model":"fixture",
                         "choices":[{"index":0, "finish_reason":"stop",
                                     "message":{"role":"assistant", "content":plan.model_dump_json()}}]}
            data = json.dumps(reply).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as upstream:
        worker = threading.Thread(target=upstream.serve_forever, daemon=True)
        worker.start()
        try:
            client = LLMClient(api_key="test", model="fixture", base_url=f"http://127.0.0.1:{upstream.server_port}/v1")
            result = client.run_structured(name="Fixture", instructions="生成测试方案", output_type=InterviewPlan, prompt="fixture")
        finally:
            upstream.shutdown()
            worker.join(2)
    assert result == plan
    assert len(observed) == 1 and observed[0][1] == "fixture"
