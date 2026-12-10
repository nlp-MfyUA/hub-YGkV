"""Bound the actual HTTP request body before parsing JSON or saving uploads."""
from starlette.datastructures import Headers
from starlette.responses import JSONResponse


class BodyLimitMiddleware:
    def __init__(self, app, limit):
        self.app = app
        self.limit = limit

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT", "PATCH", "DELETE"}:
            return await self.app(scope, receive, send)

        raw_length = Headers(scope=scope).get("content-length")
        if raw_length is not None:
            if not raw_length.isascii() or not raw_length.isdigit() or len(raw_length) > 20:
                return await JSONResponse({"ok": False, "error": "无效的请求长度"}, 400)(scope, receive, send)
            if int(raw_length) > self.limit:
                return await self.reject(scope, receive, send)

        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > self.limit:
                return await self.reject(scope, receive, send)
            body.extend(chunk)
            if not message.get("more_body"):
                break

        pending = True
        async def replay():
            nonlocal pending
            if pending:
                pending = False
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        return await self.app(scope, replay, send)

    @staticmethod
    async def reject(scope, receive, send):
        response = JSONResponse({"ok": False, "error": "请求内容超过大小限制"}, 413)
        await response(scope, receive, send)
