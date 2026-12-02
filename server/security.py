from dataclasses import dataclass
import hmac
import secrets
from threading import Lock
from time import monotonic

from fastapi import HTTPException, Request

COOKIE = "secureplay_admin"


@dataclass(frozen=True)
class Session:
    csrf: str
    deadline: float


class Sessions:
    def __init__(self):
        self.entries = {}
        self.lock = Lock()

    def create(self):
        token = secrets.token_urlsafe(32)
        session = Session(secrets.token_urlsafe(32), monotonic() + 3600)
        with self.lock:
            current = monotonic()
            self.entries = {key: value for key, value in self.entries.items() if value.deadline > current}
            if len(self.entries) >= 128:
                self.entries.pop(next(iter(self.entries)))
            self.entries[token] = session
        return token

    def get(self, token):
        with self.lock:
            session = self.entries.get(token)
            if session and session.deadline > monotonic():
                return session
        raise HTTPException(401, "Admin sign-in required.")

    def remove(self, token):
        with self.lock:
            self.entries.pop(token, None)


def authenticate(request: Request):
    return request.app.state.sessions.get(request.cookies.get(COOKIE))


def require_csrf(request: Request):
    session = authenticate(request)
    received = request.headers.get("X-CSRF-Token", "")
    if not hmac.compare_digest(session.csrf.encode("ascii"), received.encode("utf-8")):
        raise HTTPException(403, "Invalid CSRF token.")
    return session
