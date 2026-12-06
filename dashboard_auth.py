"""Short-lived Discord-issued login codes and server-side dashboard sessions."""
from dataclasses import dataclass
import hashlib
import secrets
import threading
import time
from typing import Any
from urllib.parse import urlsplit

from store_db import StoreError


@dataclass
class Session:
    guild_id: int
    user_id: int
    csrf: str
    expires: float


def public_origin(value):
    parsed = urlsplit(value.strip())
    # Accessing port validates its syntax and range.
    _ = parsed.port
    if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username is not None or any(ch.isspace() for ch in parsed.netloc) or parsed.query or parsed.fragment or parsed.path not in ('', '/'):
        raise ValueError('WEB_PUBLIC_URL cần là origin http(s), không có đường dẫn/query/credential.')
    return f'{parsed.scheme}://{parsed.netloc}'


def secure_login_origin(origin):
    parsed = urlsplit(origin)
    return parsed.scheme == 'https' or (parsed.scheme == 'http' and parsed.hostname in ('localhost', '127.0.0.1', '::1'))


class DashboardAuth:
    def __init__(self, clock=time.time, db: Any = None):
        self.clock = clock
        self.db = db
        self._initialized = False
        self._lock = threading.Lock()
        self.codes: dict[str, tuple[int, int, float]] = {}
        self.sessions: dict[str, Session] = {}
        self.login_attempts: dict[str, tuple[int, float]] = {}

    def initialize(self):
        if self.db is None:
            self._initialized = True
            return
        with self.db.connect(True) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS dashboard_sessions ("
                "token_hash TEXT PRIMARY KEY, guild_id BIGINT NOT NULL, user_id BIGINT NOT NULL, "
                "csrf TEXT NOT NULL, expires_at BIGINT NOT NULL)"
            )
            db.execute("CREATE INDEX IF NOT EXISTS dashboard_sessions_expires ON dashboard_sessions(expires_at)")
            if hasattr(self.db, "sslmode"):
                db.execute("ALTER TABLE storebot.dashboard_sessions ENABLE ROW LEVEL SECURITY")
                db.execute("REVOKE ALL ON storebot.dashboard_sessions FROM PUBLIC, anon, authenticated")
        self._initialized = True

    def _ensure_initialized(self):
        if self.db is not None and not self._initialized:
            self.initialize()

    @staticmethod
    def digest(value):
        return hashlib.sha256(value.encode('utf-8')).hexdigest()

    def prune(self):
        now = self.clock()
        self.codes = {key: value for key, value in self.codes.items() if value[2] > now}
        self.sessions = {key: value for key, value in self.sessions.items() if value.expires > now}
        self.login_attempts = {key: value for key, value in self.login_attempts.items() if value[1] > now}

    def issue(self, guild, user):
        with self._lock:
            self.prune()
            if len(self.codes) >= 1000:
                raise StoreError('Có quá nhiều mã đang chờ. Thử lại sau vài phút.')
            # Issuing a new code invalidates earlier codes for the same user/server.
            self.codes = {key: value for key, value in self.codes.items() if value[:2] != (guild, user)}
            code = secrets.token_urlsafe(24)
            self.codes[self.digest(code)] = (guild, user, self.clock() + 300)
            return code

    def exchange(self, code, peer):
        with self._lock:
            self.prune()
            now = self.clock()
            count, until = self.login_attempts.get(peer, (0, now + 60))
            if count >= 30 or len(self.login_attempts) >= 5000:
                raise StoreError('Đăng nhập quá nhanh. Chờ một phút rồi thử lại.')
            self.login_attempts[peer] = (count + 1, until)
            if not isinstance(code, str) or len(code) > 100:
                raise StoreError('Mã đăng nhập không hợp lệ.')
            grant = self.codes.pop(self.digest(code.strip()), None)
            if not grant:
                raise StoreError('Mã đã hết hạn hoặc đã dùng. Lấy mã mới bằng /dashboard trong Discord.')
            if self.db is None and len(self.sessions) >= 1000:
                raise StoreError('Quá nhiều phiên đăng nhập. Thử lại sau.')
            token = secrets.token_urlsafe(32)
            token_hash = self.digest(token)
            expires = int(now) + 8 * 3600
            session = Session(grant[0], grant[1], secrets.token_urlsafe(24), expires)
        if self.db is not None:
            self._ensure_initialized()
            with self.db.connect(True) as db:
                db.execute("DELETE FROM dashboard_sessions WHERE expires_at <= ?", (int(now),))
                total = db.execute("SELECT count(*) AS total FROM dashboard_sessions").fetchone()["total"]
                if total >= 1000:
                    raise StoreError('Quá nhiều phiên đăng nhập. Thử lại sau.')
                db.execute(
                    "INSERT INTO dashboard_sessions(token_hash,guild_id,user_id,csrf,expires_at) VALUES(?,?,?,?,?)",
                    (token_hash, session.guild_id, session.user_id, session.csrf, int(session.expires)),
                )
        with self._lock:
            self.sessions[token_hash] = session
        return token, session

    def get(self, token):
        if not isinstance(token, str) or len(token) > 100:
            return None
        token_hash = self.digest(token)
        now = self.clock()
        with self._lock:
            session = self.sessions.get(token_hash)
            if session and session.expires > now:
                return session
            self.sessions.pop(token_hash, None)
        if self.db is not None:
            self._ensure_initialized()
            with self.db.connect() as db:
                row = db.execute(
                    "SELECT guild_id, user_id, csrf, expires_at FROM dashboard_sessions WHERE token_hash=?",
                    (token_hash,),
                ).fetchone()
            if row:
                if row["expires_at"] > now:
                    session = Session(row["guild_id"], row["user_id"], row["csrf"], row["expires_at"])
                    with self._lock:
                        self.sessions[token_hash] = session
                    return session
                with self.db.connect(True) as db:
                    db.execute("DELETE FROM dashboard_sessions WHERE token_hash=?", (token_hash,))
        return None

    def revoke(self, token):
        if not isinstance(token, str):
            return
        token_hash = self.digest(token)
        with self._lock:
            self.sessions.pop(token_hash, None)
        if self.db is not None:
            self._ensure_initialized()
            with self.db.connect(True) as db:
                db.execute("DELETE FROM dashboard_sessions WHERE token_hash=?", (token_hash,))
