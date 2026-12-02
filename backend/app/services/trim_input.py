"""
Leading and trailing spaces are removed from every text value people send (JSON bodies of
POST / PUT / PATCH), before validation, so "  Lemon " is saved as "Lemon" everywhere and a
value of only spaces counts as empty. Secrets are passed on exactly as typed (a password may
start or end with a space).
"""

import json
import re

_KEEP = re.compile(r"password|passkey|token|secret|otp", re.I)
_METHODS = {"POST", "PUT", "PATCH"}


def trim_values(value, key: str = ""):
    if isinstance(value, str):
        return value if _KEEP.search(key) else value.strip()
    if isinstance(value, list):
        return [trim_values(v, key) for v in value]
    if isinstance(value, dict):
        return {k: trim_values(v, str(k)) for k, v in value.items()}
    return value


class TrimJsonMiddleware:
    """ASGI middleware: rewrites JSON request bodies with trimmed text values."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") not in _METHODS:
            return await self.app(scope, receive, send)
        headers = dict(scope.get("headers") or [])
        if b"application/json" not in headers.get(b"content-type", b""):
            return await self.app(scope, receive, send)

        chunks, more = [], True
        while more:
            message = await receive()
            if message["type"] != "http.request":
                return await self.app(scope, _replay([message], receive), send)
            chunks.append(message.get("body", b""))
            more = message.get("more_body", False)
        body = b"".join(chunks)
        try:
            new_body = json.dumps(trim_values(json.loads(body))).encode() if body else body
        except (ValueError, UnicodeDecodeError):
            new_body = body  # not valid JSON: let the endpoint report it as before
        scope = dict(scope)
        scope["headers"] = [(k, v) for k, v in scope["headers"] if k != b"content-length"] + [
            (b"content-length", str(len(new_body)).encode())]
        await self.app(scope, _replay([{"type": "http.request", "body": new_body, "more_body": False}], receive), send)


def _replay(messages, original):
    """The (rewritten) body first; after that the real connection (e.g. its disconnect)."""
    queue = list(messages)

    async def receive():
        return queue.pop(0) if queue else await original()
    return receive
