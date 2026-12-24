import os
from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from auto_quote.routes.paths import ApiPaths


# The tool has no login and runs on the user's own machine, so any page open in the same browser could try to call it. The guard lets
# only the tool's own pages through:
# - The host name must be the machine's own (or one named in ALLOWED_HOSTS, separated by commas); this stops foreign names that are
#   made to point to this machine.
# - A call that the browser marks as coming from another site is refused.
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
OWN_REQUESTS = ("same-origin", "none")
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
MAX_BODY_BYTES = 150 * 1024 * 1024
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "SAMEORIGIN",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Content-Security-Policy": "frame-ancestors 'self'",
}


class _BodyTooLargeError(Exception):
    pass


class RequestGuardMiddleware:
    def __init__(self, app: ASGIApp, allowed_hosts: tuple[str, ...] | None = None, max_body_bytes: int = MAX_BODY_BYTES):
        self.app = app
        configured = tuple(host.strip().lower() for host in os.getenv("ALLOWED_HOSTS", "").split(",") if host.strip())
        self.allowed_hosts = allowed_hosts or LOCAL_HOSTS + configured
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        is_api = scope["path"].startswith(ApiPaths.API)
        started = False

        async def send_with_headers(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                headers = MutableHeaders(scope=message)
                for name, value in SECURITY_HEADERS.items():
                    headers.setdefault(name, value)
                # Customer data does not stay behind in the browser's cache.
                if is_api:
                    headers.setdefault("Cache-Control", "no-store")
            await send(message)

        headers = Headers(scope=scope)
        refusal = self._refusal(scope["method"], is_api, headers)
        if refusal is not None:
            await refusal(scope, receive, send_with_headers)
            return

        received = 0

        async def receive_limited() -> Message:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > self.max_body_bytes:
                raise _BodyTooLargeError
            return message

        try:
            await self.app(scope, receive_limited, send_with_headers)
        except _BodyTooLargeError:
            if not started:
                await _too_large()(scope, receive, send_with_headers)

    def _refusal(self, method: str, is_api: bool, headers: Headers) -> JSONResponse | None:
        host = headers.get("host", "")
        if _host_name(f"//{host}") not in self.allowed_hosts:
            return JSONResponse({"detail": "Unbekannte Adresse"}, status_code=400)
        origin = headers.get("origin")
        site = headers.get("sec-fetch-site")
        is_foreign = (site is not None and site not in OWN_REQUESTS) or (origin is not None and urlsplit(origin).netloc != host)
        if is_foreign and (is_api or method not in SAFE_METHODS):
            return JSONResponse({"detail": "Aufruf von einer fremden Seite abgelehnt"}, status_code=403)
        length = headers.get("content-length", "0")
        if not length.isdigit() or int(length) > self.max_body_bytes:
            return _too_large()
        return None


def _host_name(address: str) -> str:
    try:
        return (urlsplit(address).hostname or "").lower()
    except ValueError:
        return ""


def _too_large() -> JSONResponse:
    return JSONResponse({"detail": "Die Datei ist zu gross"}, status_code=413)
