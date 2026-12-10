"""JEV provider client and transport primitives without product evaluation rules."""
import json
import socket
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from pydantic import ValidationError

from config import JEV_RETRIES
from models import JEVInterviewState, JEVQuestionDefinition, JEVRequest, JEVResponse


class JEVClient:
    """Send typed requests to a JEV-compatible decision endpoint."""

    def __init__(self, *, url: str, model: str, timeout: float = 30, retries: int = JEV_RETRIES):
        self.url = url
        self.model = model
        self.timeout = timeout
        self.retries = retries

    def request(self, *, state, questions: dict[str, JEVQuestionDefinition], api_key: str):
        """Return a validated provider response and empty error, or an error message."""
        if not self.url or not self.model:
            return None, "缺少 JEV_URL 或 JEV_MODEL 配置"
        request_model = JEVRequest(
            model=self.model,
            state=JEVInterviewState.model_validate(state),
            questions=questions,
        )
        body = json.dumps(request_model.model_dump(mode="json", exclude_unset=True), ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            self.url,
            data=body,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            method="POST",
        )
        for attempt in range(self.retries + 1):
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    return JEVResponse.model_validate_json(response.read()), ""
            except urllib.error.HTTPError as exc:
                exc.close()
                message = f"JEV 请求失败（HTTP {exc.code}）"
                retryable = exc.code in {429, 500, 502, 503, 504}
            except (TimeoutError, urllib.error.URLError, OSError) as exc:
                message = "JEV 接口连接失败"
                retryable = isinstance(getattr(exc, "reason", exc), (TimeoutError, socket.timeout))
            except (ValidationError, ValueError):
                return None, "JEV 返回格式无效"
            if not retryable or attempt == self.retries:
                return None, message
            time.sleep(min(0.5 * 3 ** attempt, 4))


def request_batches(client, *, state, batches, api_key):
    def send(questions):
        return client.request(state=state, questions=questions, api_key=api_key)
    if len(batches) <= 1:
        return [send(batch) for batch in batches]
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="jev") as pool:
        return list(pool.map(send, batches))
