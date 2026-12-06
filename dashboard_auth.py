"""Short-lived Discord-issued login codes and server-side dashboard sessions."""
from dataclasses import dataclass
import hashlib
import secrets
import time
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
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.codes = {}
        self.sessions = {}
        self.login_attempts = {}

    @staticmethod
    def digest(value):
        return hashlib.sha256(value.encode('utf-8')).hexdigest()

    def prune(self):
        now = self.clock()
        self.codes = {key: value for key, value in self.codes.items() if value[2] > now}
        self.sessions = {key: value for key, value in self.sessions.items() if value.expires > now}
        self.login_attempts = {key: value for key, value in self.login_attempts.items() if value[1] > now}

    def issue(self, guild, user):
        self.prune()
        if len(self.codes) >= 1000:
            raise StoreError('Có quá nhiều mã đang chờ. Thử lại sau vài phút.')
        # Issuing a new code invalidates earlier codes for the same user/server.
        self.codes = {key: value for key, value in self.codes.items() if value[:2] != (guild, user)}
        code = secrets.token_urlsafe(24)
        self.codes[self.digest(code)] = (guild, user, self.clock() + 300)
        return code

    def exchange(self, code, peer):
        self.prune()
        count, until = self.login_attempts.get(peer, (0, self.clock() + 60))
        if count >= 30 or len(self.login_attempts) >= 5000:
            raise StoreError('Đăng nhập quá nhanh. Chờ một phút rồi thử lại.')
        self.login_attempts[peer] = (count + 1, until)
        if not isinstance(code, str) or len(code) > 100:
            raise StoreError('Mã đăng nhập không hợp lệ.')
        grant = self.codes.pop(self.digest(code.strip()), None)
        if not grant:
            raise StoreError('Mã đã hết hạn hoặc đã dùng. Lấy mã mới bằng /dashboard trong Discord.')
        if len(self.sessions) >= 1000:
            raise StoreError('Quá nhiều phiên đăng nhập. Thử lại sau.')
        token = secrets.token_urlsafe(32)
        session = Session(grant[0], grant[1], secrets.token_urlsafe(24), self.clock() + 8 * 3600)
        self.sessions[self.digest(token)] = session
        return token, session

    def get(self, token):
        if not isinstance(token, str) or len(token) > 100:
            return None
        session = self.sessions.get(self.digest(token))
        if session and session.expires > self.clock():
            return session
        self.sessions.pop(self.digest(token), None)
        return None

    def revoke(self, token):
        if isinstance(token, str):
            self.sessions.pop(self.digest(token), None)
