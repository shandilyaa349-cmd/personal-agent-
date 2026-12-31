"""Bound private API requests before JSON parsing; prevent caching of responses.

Responses, including event streams and downloads, are passed through without
buffering. Existing stricter endpoint limits still apply.
"""
from fastapi import HTTPException
from starlette.responses import JSONResponse

# The largest existing approved file upload is 256 KiB, base64 in a JSON
# envelope (349,528 ASCII bytes plus metadata). One MiB accommodates that
# envelope and current smaller JSON structures with headroom, while rejecting
# unbounded request buffering before normal FastAPI schema validation.
MAX_API_BODY_BYTES = 1024 * 1024


class PrivateAPIHeaders:
    def __init__(self, app, max_body=MAX_API_BODY_BYTES):
        self.app = app
        self.max_body = max_body

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or not scope.get("path", "").startswith("/api/"):
            await self.app(scope, receive, send)
            return

        async def secure_send(message):
            if message.get("type") == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", [])
                           if k.lower() not in (b"cache-control", b"pragma", b"x-content-type-options", b"referrer-policy")]
                headers.extend([(b"cache-control", b"no-store"), (b"pragma", b"no-cache"),
                                (b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"no-referrer")])
                message = {**message, "headers": headers}
            await send(message)

        async def reject(status, detail):
            await JSONResponse(status_code=status, content={"detail": detail})(scope, receive, secure_send)

        if self.max_body is None:
            # The separate signed TLS phone listener owns its stricter
            # length, timeout and transport policy; do not change its denials.
            await self.app(scope, receive, secure_send)
            return

        # Reject oversized declared lengths without reading a single body
        # frame. A chunked/no-length request must still satisfy the same bound.
        lengths = [v for k, v in scope.get("headers", []) if k.lower() == b"content-length"]
        if lengths:
            # Avoid parsing arbitrarily large integers or allowing ambiguous
            # duplicate Content-Length values even on direct ASGI invocations.
            length = lengths[0]
            if len(lengths) != 1 or not length.isdigit():
                await reject(400, "Invalid API request length")
                return
            significant = length.lstrip(b"0") or b"0"
            if len(significant) > len(str(self.max_body)) or int(significant) > self.max_body:
                await reject(413, "API request body exceeds limit")
                return

        observed = 0

        async def bounded_receive():
            nonlocal observed
            frame = await receive()
            if frame.get("type") == "http.request":
                observed += len(frame.get("body", b""))
                if observed > self.max_body:
                    # FastAPI already handles HTTPException from a route's
                    # receive/stream; never hand the excessive frame to its
                    # request body buffer or log any request content.
                    raise HTTPException(413, "API request body exceeds limit")
            return frame

        await self.app(scope, bounded_receive, secure_send)
