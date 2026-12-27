"""Garde-fous HTTP du simulateur local, pas un mécanisme d'authentification."""
import re

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

_HOST = re.compile(r"(localhost|127\.0\.0\.1|\[::1\])(?::([0-9]{1,5}))?", re.ASCII | re.IGNORECASE)
_UI_CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
           "connect-src 'self'; img-src 'self' data:; object-src 'none'; "
           "base-uri 'none'; frame-ancestors 'none'; form-action 'self'")


def local_origin(host, scheme):
    match = _HOST.fullmatch(host)
    if not match or scheme not in ("http", "https"):
        return None
    default = 443 if scheme == "https" else 80
    port = int(match[2]) if match[2] else default
    if not 1 <= port <= 65535:
        return None
    suffix = f":{port}" if port != default else ""
    return f"{scheme}://{match[1].lower()}{suffix}"


class LocalHttpGuard:
    """N'accepte que les noms de bouclage ; protège les appels navigateur croisés."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        headers = Headers(scope=scope)
        hosts = headers.getlist("host")
        origin = local_origin(hosts[0], scope["scheme"]) if len(hosts) == 1 else None
        api = scope["path"].startswith("/api/")
        unsafe = scope["method"] not in ("GET", "HEAD", "OPTIONS")
        origins = headers.getlist("origin")
        fetch_sites = headers.getlist("sec-fetch-site")

        async def secured_send(message):
            if message["type"] == "http.response.start":
                response = MutableHeaders(scope=message)
                response["X-Content-Type-Options"] = "nosniff"
                response["X-Frame-Options"] = "DENY"
                response["Referrer-Policy"] = "no-referrer"
                if api or scope["path"] in ("/", "/health"):
                    response["Cache-Control"] = "no-store"
                if scope["path"] == "/":
                    response["Content-Security-Policy"] = _UI_CSP
            await send(message)

        code = None
        if origin is None:
            code = "LOCAL_HOST_REQUIRED"
        elif api or unsafe:
            if origins and (len(origins) != 1 or origins[0] != origin):
                code = "CROSS_ORIGIN_DENIED"
            elif fetch_sites and (len(fetch_sites) != 1 or fetch_sites[0] not in ("same-origin", "none")):
                code = "CROSS_ORIGIN_DENIED"
        if code:
            response = JSONResponse({
                "code": code, "detail": "Accès local à la même origine requis.", "simulation": True
            }, status_code=403, headers={"Cache-Control": "no-store"})
            return await response(scope, receive, secured_send)
        await self.app(scope, receive, secured_send)
