"""Part 7: passwords, sign-in protection, roles and CSRF. All checks run ON THE SERVER.

Roles (README 4.4):
  ops         sees pending drafts and tickets, opens evidence, approves / edits / rejects / replies
  supervisor  all tickets incl. overdue, approves, reassigns, sees who approved what (audit)
  admin       users and roles, links Telegram chats to customers; can NOT approve replies
"""
import hashlib
import hmac
import secrets
import time
from functools import wraps

from starlette.responses import PlainTextResponse, RedirectResponse

PERMISSIONS = {
    "view_tickets": {"ops", "supervisor"},
    "approve": {"ops", "supervisor"},
    "reassign": {"supervisor"},
    "view_all_tickets": {"supervisor"},
    "view_audit": {"supervisor"},
    "manage_users": {"admin"},
    "link_chats": {"admin"},
    "reveal": {"ops", "supervisor"},
    "chatbot": {"ops", "supervisor"},
    "knowledge": {"ops", "supervisor", "admin"},      # read the procedure register and case library
}
ROLE_LABELS = {"ops": "Operations Executive", "supervisor": "Supervisor", "admin": "Admin"}


# ---------------------------------------------------------------- passwords
def hash_password(password: str) -> str:
    """scrypt (Python standard library): slow on purpose, with a random salt per user."""
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt_hex, digest_hex = stored.split("$")
        digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt_hex), n=2**14, r=8, p=1)
        return hmac.compare_digest(digest.hex(), digest_hex)
    except ValueError:
        return False


def password_problem(password: str) -> str | None:
    if len(password) < 10:
        return "Password must have at least 10 characters."
    if password.lower() == password or not any(c.isdigit() for c in password):
        return "Use upper and lower case letters and at least one digit."
    return None


# ------------------------------------------------- sign-in brute-force guard
_failures: dict[str, list[float]] = {}
LOCK_AFTER, LOCK_SECONDS = 5, 300


def is_locked(username: str) -> bool:
    recent = [t for t in _failures.get(username.lower(), []) if time.time() - t < LOCK_SECONDS]
    _failures[username.lower()] = recent
    return len(recent) >= LOCK_AFTER


def record_failure(username: str) -> None:
    _failures.setdefault(username.lower(), []).append(time.time())


def clear_failures(username: str) -> None:
    _failures.pop(username.lower(), None)


# ---------------------------------------------------------------- sessions
def current_user(request) -> dict | None:
    return request.session.get("user")


def can(user: dict | None, permission: str) -> bool:
    return bool(user) and user["role"] in PERMISSIONS[permission]


def requires(permission: str):
    """Decorator for a route. A direct request is refused exactly like a hidden button would be."""
    def decorator(handler):
        @wraps(handler)
        async def wrapper(request):
            user = current_user(request)
            if not user:
                return RedirectResponse("/login", status_code=303)
            if not can(user, permission):
                return PlainTextResponse("403 Forbidden: your role may not do this.", status_code=403)
            if request.method == "POST" and not await csrf_ok(request):
                return PlainTextResponse("403 Forbidden: invalid form token.", status_code=403)
            return await handler(request)
        return wrapper
    return decorator


def csrf_token(request) -> str:
    if "csrf" not in request.session:
        request.session["csrf"] = secrets.token_urlsafe(24)
    return request.session["csrf"]


async def csrf_ok(request) -> bool:
    form = await request.form()
    return hmac.compare_digest(str(form.get("csrf", "")), request.session.get("csrf", "-"))