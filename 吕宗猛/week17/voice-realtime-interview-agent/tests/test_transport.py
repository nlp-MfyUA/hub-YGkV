import asyncio
import threading

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from agent.session_events import SessionEvents
from config import _int_setting
from router.app import create_app


@pytest.mark.parametrize("prefix", ["", "/voice-interview"])
def test_signed_entry_and_api(prefix, monkeypatch):
    monkeypatch.setenv("ACCESS_SIGN", "test-sign")
    client = TestClient(create_app())
    for method, route in [("get", "/history"), ("get", "/events"), ("post", "/close"), ("delete", "/history/example")]:
        denied = client.request(method, prefix + "/api" + route)
        assert denied.status_code == 403 and denied.json()["ok"] is False
    with pytest.raises(WebSocketDisconnect) as closed:
        with client.websocket_connect(prefix + "/api/audio/ws?session_id=test"):
            pass
    assert closed.value.code == 4403
    response = client.get((prefix or "/") + "?sign=test-sign")
    assert response.status_code == 200 and "sign=" not in str(response.url)
    assert client.get(prefix + "/api/history").status_code == 200


def test_chunked_limit_and_safe_errors(monkeypatch):
    import router.app as routes
    monkeypatch.setattr(routes, "MAX_JSON_BODY_BYTES", 8)
    monkeypatch.setenv("ACCESS_SIGN", "")
    app = routes.create_app()
    # Run through the same middleware and inspect only the public error envelope.
    from fastapi.routing import APIRoute
    def fails():
        raise RuntimeError("private detail")
    app.router.routes.insert(0, APIRoute("/test-error", fails))
    client = TestClient(app, raise_server_exceptions=False)
    assert client.post("/api/document", content=iter([b"12345", b"67890"])).status_code == 413
    error = client.get("/test-error")
    assert error.status_code == 500 and error.json()["error_id"]
    assert "private detail" not in error.text


def test_async_event_delivery_and_limit():
    async def check():
        events = SessionEvents(capacity=2)
        pending = asyncio.create_task(events.get())
        await asyncio.sleep(0)
        producer = threading.Thread(target=events.put, args=({"type": "ready"},))
        producer.start()
        assert (await asyncio.wait_for(pending, 1))["type"] == "ready"
        producer.join()
        for name in ["local.ping", "update", "local.closed"]:
            events.put({"type": name})
        assert (await events.get())["type"] == "update"
        assert (await events.get())["type"] == "local.closed"
    asyncio.run(check())


def test_config_empty_integer(monkeypatch):
    monkeypatch.setenv("TEST_INT", "invalid")
    assert _int_setting("TEST_INT", 30) == 30
