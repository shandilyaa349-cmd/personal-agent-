"""Prevent HTTP caching of private API responses without buffering streams."""
class PrivateAPIHeaders:
    def __init__(self, app):
        self.app = app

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

        await self.app(scope, receive, secure_send)
