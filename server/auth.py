"""Đăng nhập khách bằng email: lưu thành viên + phiên trong SQLite, mỗi tài khoản chỉ 1 máy.

- Đăng nhập máy mới -> phiên cũ bị đánh dấu "kicked" (máy cũ nhận thông báo "đã đăng nhập ở máy khác").
- TEST_EMAILS: danh sách email cho qua luôn (chạy thử trên máy, không hỏi Exness).
- EXNESS_CHECK=0: tắt kiểm tra Exness thật, chỉ email trong TEST_EMAILS vào được.
"""
import logging
import os
import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("auth")

SESSION_DAYS = 30


@dataclass
class Session:
    email: str
    status: str  # ok | kicked | expired | invalid


class AuthDB:
    def __init__(self, path: Path):
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._lock = threading.Lock()
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS members (
                email TEXT PRIMARY KEY,
                client_uid TEXT DEFAULT '',
                volume_lots REAL DEFAULT 0,
                eligible INTEGER DEFAULT 0,
                reason TEXT DEFAULT '',
                source TEXT DEFAULT '',        -- exness | test
                first_seen INTEGER,
                checked_at INTEGER,
                last_login INTEGER
            );
            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                email TEXT NOT NULL,
                created INTEGER NOT NULL,
                expires INTEGER NOT NULL,
                ip TEXT DEFAULT '',
                ua TEXT DEFAULT '',
                revoked TEXT DEFAULT ''        -- '' | kicked | logout | ineligible
            );
            CREATE INDEX IF NOT EXISTS sessions_email ON sessions(email);
        """)

    # ---------- thành viên ----------
    def save_member(self, email: str, *, eligible: bool, reason: str, source: str,
                    client_uid: str = "", volume_lots: float = 0.0, login: bool = False):
        now = int(time.time())
        with self._lock:
            self._db.execute("""
                INSERT INTO members(email, client_uid, volume_lots, eligible, reason, source,
                                    first_seen, checked_at, last_login)
                VALUES (?,?,?,?,?,?,?,?,?)
                ON CONFLICT(email) DO UPDATE SET
                    client_uid=excluded.client_uid, volume_lots=excluded.volume_lots,
                    eligible=excluded.eligible, reason=excluded.reason, source=excluded.source,
                    checked_at=excluded.checked_at,
                    last_login=COALESCE(excluded.last_login, members.last_login)
            """, (email, client_uid, volume_lots, int(eligible), reason, source, now, now, now if login else None))

    def members(self) -> list[dict]:
        with self._lock:
            cur = self._db.execute("SELECT * FROM members ORDER BY last_login DESC")
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    # ---------- phiên ----------
    def new_session(self, email: str, ip: str, ua: str) -> tuple[str, list[str]]:
        """Tạo phiên mới; các phiên còn hiệu lực của email này bị đá. Trả (token mới, các token bị đá)."""
        token = secrets.token_urlsafe(32)
        now = int(time.time())
        with self._lock:
            old = [r[0] for r in self._db.execute(
                "SELECT token FROM sessions WHERE email=? AND revoked='' AND expires>?", (email, now))]
            self._db.execute("UPDATE sessions SET revoked='kicked' WHERE email=? AND revoked=''", (email,))
            self._db.execute("INSERT INTO sessions(token,email,created,expires,ip,ua) VALUES (?,?,?,?,?,?)",
                             (token, email, now, now + SESSION_DAYS * 86400, ip, ua[:200]))
            # dọn phiên cũ quá 7 ngày sau khi hết hạn/bị thu hồi
            self._db.execute("DELETE FROM sessions WHERE expires<? OR (revoked<>'' AND created<?)",
                             (now - 7 * 86400, now - (SESSION_DAYS + 7) * 86400))
        return token, old

    def check(self, token: str | None) -> Session:
        if not token:
            return Session("", "invalid")
        with self._lock:
            r = self._db.execute("SELECT email, expires, revoked FROM sessions WHERE token=?", (token,)).fetchone()
        if not r:
            return Session("", "invalid")
        email, expires, revoked = r
        if revoked == "kicked":
            return Session(email, "kicked")
        if revoked:
            return Session(email, "invalid" if revoked == "logout" else revoked)
        if expires < time.time():
            return Session(email, "expired")
        return Session(email, "ok")

    def active_sessions(self) -> dict[str, dict]:
        """email -> phiên còn hiệu lực mới nhất (token, giờ tạo, ip, trình duyệt)."""
        now = int(time.time())
        with self._lock:
            rows = self._db.execute(
                "SELECT email, token, created, ip, ua FROM sessions WHERE revoked='' AND expires>? ORDER BY created",
                (now,)).fetchall()
        return {r[0]: {"token": r[1], "created": r[2], "ip": r[3], "ua": r[4]} for r in rows}

    def logins_since(self, ts: int) -> int:
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM sessions WHERE created>=?", (ts,)).fetchone()[0]

    def revoke(self, token: str, why: str = "logout"):
        with self._lock:
            self._db.execute("UPDATE sessions SET revoked=? WHERE token=? AND revoked=''", (why, token))

    def revoke_email(self, email: str, why: str) -> list[str]:
        with self._lock:
            toks = [r[0] for r in self._db.execute(
                "SELECT token FROM sessions WHERE email=? AND revoked=''", (email,))]
            self._db.execute("UPDATE sessions SET revoked=? WHERE email=? AND revoked=''", (why, email))
        return toks


def test_emails() -> set[str]:
    return {e.strip().lower() for e in os.getenv("TEST_EMAILS", "").split(",") if e.strip()}


def exness_enabled() -> bool:
    return os.getenv("EXNESS_CHECK", "1").strip() not in ("0", "false", "no", "")


class RateLimit:
    """Giới hạn số lần thử đăng nhập theo IP (chống dò email hàng loạt)."""

    def __init__(self, max_hits: int, window_sec: int):
        self.max, self.win = max_hits, window_sec
        self._hits: dict[str, list[float]] = {}

    def allow(self, key: str) -> bool:
        now = time.time()
        hits = [t for t in self._hits.get(key, []) if now - t < self.win]
        if len(hits) >= self.max:
            self._hits[key] = hits
            return False
        hits.append(now)
        self._hits[key] = hits
        if len(self._hits) > 5000:  # dọn bớt
            self._hits = {k: v for k, v in self._hits.items() if v and now - v[-1] < self.win}
        return True
