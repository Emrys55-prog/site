"""Security headers, the admin login, and webhook signature checking."""
import base64
import hashlib
import hmac
import os
import re

from fastapi import HTTPException, Request

from app.ratelimit import limiter

NO_CSP_PATHS = ("/docs", "/redoc", "/openapi.json")


def _admin_path() -> str:
    """The private admin address. Change it with ADMIN_PATH in .env (letters, numbers, - and _ only)."""
    value = "/" + os.getenv("ADMIN_PATH", "/MOM").strip().strip("/")
    return value if re.fullmatch(r"/[A-Za-z0-9_-]{2,40}", value) else "/MOM"


ADMIN_PATH = _admin_path()


def is_admin_path(path: str) -> bool:
    return path == ADMIN_PATH or path.startswith(ADMIN_PATH + "/")


def is_secure(request: Request) -> bool:
    forwarded = request.headers.get("x-forwarded-proto", "").split(",")[0].strip()
    return request.url.scheme == "https" or forwarded == "https"


def make_csp(nonce: str, secure: bool) -> str:
    parts = [
        "default-src 'self'",
        f"script-src 'self' 'nonce-{nonce}'",   # only our files and our one inline script
        "style-src 'self'",
        "style-src-attr 'unsafe-inline'",        # tiny style="..." values (animation delays, bar widths)
        "img-src 'self' data:",
        "font-src 'self'",
        "connect-src 'self'",
        "frame-ancestors 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "object-src 'none'",
    ]
    if secure:  # on plain http (localhost) this would break the page
        parts.append("upgrade-insecure-requests")
    return "; ".join(parts)


def apply_security_headers(request: Request, response) -> None:
    secure = is_secure(request)
    path = request.url.path
    headers = response.headers
    headers["X-Content-Type-Options"] = "nosniff"
    headers["X-Frame-Options"] = "DENY"
    headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
    headers["Cross-Origin-Opener-Policy"] = "same-origin"
    if not path.startswith(NO_CSP_PATHS):
        headers["Content-Security-Policy"] = make_csp(getattr(request.state, "csp_nonce", ""), secure)
    if secure:
        headers["Strict-Transport-Security"] = "max-age=31536000"
    if path.startswith("/api/") or is_admin_path(path):
        headers["Cache-Control"] = "no-store"
    elif path.startswith("/static/") and response.status_code == 200:
        if request.query_params.get("v"):
            headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            headers["Cache-Control"] = "public, max-age=3600"
    elif headers.get("Content-Type", "").startswith("text/html"):
        headers["Cache-Control"] = "no-store"
    if is_admin_path(path):
        headers["X-Robots-Tag"] = "noindex, nofollow"


def verify_signature(secret: str, body: bytes, header: str) -> bool:
    """Check an HMAC-SHA256 signature sent as `sha256=<hex>`."""
    if not secret or not header:
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    got = header[7:] if header.startswith("sha256=") else header
    return hmac.compare_digest(expected, got)


def require_admin(request: Request) -> None:
    """HTTP Basic login for /admin. If ADMIN_PASSWORD is not set, /admin does not exist."""
    password = os.getenv("ADMIN_PASSWORD")
    if not password:
        raise HTTPException(status_code=404)
    user = os.getenv("ADMIN_USER", "admin")
    ip = request.client.host if request.client else "unknown"
    key = f"admin-fail:{ip}"
    if limiter.count(key, 900) >= 10:  # too many wrong guesses: lock out for a while
        raise HTTPException(status_code=429, detail="Too many attempts")
    supplied_user = supplied_pass = ""
    header = request.headers.get("authorization", "")
    if header.lower().startswith("basic "):
        try:
            supplied_user, _, supplied_pass = base64.b64decode(header[6:]).decode().partition(":")
        except Exception:
            pass
    ok_user = hmac.compare_digest(supplied_user.encode(), user.encode())
    ok_pass = hmac.compare_digest(supplied_pass.encode(), password.encode())
    if not (ok_user and ok_pass):
        limiter.allow(key, 10, 900)  # record the failure
        raise HTTPException(status_code=401, headers={"WWW-Authenticate": 'Basic realm="Admin"'})

