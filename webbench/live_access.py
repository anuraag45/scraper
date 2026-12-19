"""Authenticated anonymous workspaces and persistent public usage reservations."""
import hashlib
import hmac
import os
import secrets
import time

from fastapi import HTTPException, Request

from .live_db import scalar, transaction

COOKIE = "webbench_workspace"
SESSION_AGE = 7 * 86400
GLOBAL_JOBS = 48
WORKSPACE_JOBS = 8
SOURCE_JOBS = 24
HOST_JOBS = 12


def public_mode():
    return os.getenv("WEBBENCH_PUBLIC", "") == "yes"


def secret():
    key = os.getenv("WEBBENCH_SESSION_SECRET", "").encode()
    if len(key) < 32:
        raise RuntimeError("WEBBENCH_SESSION_SECRET must contain at least 32 characters")
    return key


def signature(value):
    return hmac.new(secret(), value.encode(), hashlib.sha256).hexdigest()


def source_id(request):
    # Never trust caller-controlled forwarding headers. A shared proxy safely
    # shares this additional quota; authenticated workspace and global caps remain.
    source = request.client.host if request.client else "unknown"
    return signature("source:" + source)


def issue():
    subject = secrets.token_hex(24)
    body = f"{subject}.{int(time.time()) + SESSION_AGE}"
    return f"{body}.{signature(body)}"


def verify(token):
    try:
        subject, expires, mac = token.split(".")
        if len(subject) != 48 or any(c not in "0123456789abcdef" for c in subject):
            return None
        if len(expires) > 12 or not expires.isdecimal() or int(expires) <= time.time():
            return None
        if not hmac.compare_digest(mac, signature(f"{subject}.{expires}")):
            return None
        return subject
    except (ValueError, AttributeError):
        return None


def origin_allowed(request):
    origin = request.headers.get("origin")
    if not origin:
        return request.cookies.get(COOKIE) is None
    host = request.headers.get("host", "")
    if origin == "https://" + host:
        return True
    return (os.getenv("WEBBENCH_LOCAL_PUBLIC_TEST") == "yes"
            and host.split(":")[0] in {"localhost", "127.0.0.1", "testserver"}
            and origin == "http://" + host)


def access(request: Request):
    authorization = request.headers.get("authorization", "")
    operator = os.getenv("WEBBENCH_TOKEN", "")
    if not public_mode():
        if len(operator) >= 24 and secrets.compare_digest(authorization.encode(), ("Bearer " + operator).encode()):
            return "operator"
        raise HTTPException(401, "private lab token required")
    bearer = authorization.removeprefix("Bearer ") if authorization.startswith("Bearer ") else None
    subject = verify(bearer or request.cookies.get(COOKIE, ""))
    if not subject:
        raise HTTPException(401, "create a workspace first")
    if request.method != "GET" and not bearer and not origin_allowed(request):
        raise HTTPException(403, "same-origin request required")
    return subject


def reserve(connection, kind, scope, amount, limit):
    now = time.time()
    used = scalar(connection, "SELECT COALESCE(SUM(amount),0) AS used FROM live_usage WHERE kind=? AND scope=? AND at>?",
                  (kind, scope, now - 86400))
    if used + amount > limit:
        raise HTTPException(429, "daily public quota reached; retry tomorrow")
    connection.execute("INSERT INTO live_usage(kind,scope,at,amount) VALUES(?,?,?,?)", (kind, scope, now, amount))


def create_session(request):
    if not public_mode():
        raise HTTPException(404, "not found")
    if not origin_allowed(request):
        raise HTTPException(403, "same-origin request required")
    with transaction() as connection:
        connection.execute("DELETE FROM live_usage WHERE at<?", (time.time() - 86400,))
        reserve(connection, "sessions", "global", 1, 100)
        reserve(connection, "sessions", source_id(request), 1, 30)
    return issue()
