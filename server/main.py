"""Máy chủ dữ liệu KN Trading Chart: đọc giá từ MT5, phục vụ cho web chart.

Chạy thử:  .venv\\Scripts\\python.exe -m uvicorn main:app --port 8000
"""
import asyncio
import csv
import io
import logging
import os
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from auth import AuthDB, RateLimit, exness_enabled, test_emails
from exness_client import ExnessClient, ExnessError
from mt5_client import TIMEFRAMES, MT5Client, MT5Error

HERE = Path(__file__).resolve().parent
load_dotenv(HERE / ".env")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def parse_symbols(raw: str) -> dict[str, str]:
    out = {}
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        web, _, mt = part.partition(":")
        out[web.strip().upper()] = (mt or web).strip()
    return out


SYMBOLS = parse_symbols(os.getenv("SYMBOLS", "XAUUSD"))
client = MT5Client(SYMBOLS, int(os.getenv("SERVER_TZ_OFFSET", "0")))

DATA = HERE / "data"
DATA.mkdir(exist_ok=True)
db = AuthDB(DATA / "members.db")
exness: ExnessClient | None = None
login_limit = RateLimit(int(os.getenv("LOGIN_PER_10MIN", "10")), 600)
VN_TZ = timezone(timedelta(hours=7))
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")

# Bộ nhớ đệm ngắn để nhiều người mở cùng chart không hỏi MT5 liên tục
_cache: dict[tuple, tuple[float, list]] = {}
CACHE_SEC = 1.0


PUSH_SEC = 0.5
clients: dict[WebSocket, tuple[str, str] | None] = {}  # kết nối -> (mã, khung) đang xem
ws_tokens: dict[WebSocket, str] = {}  # kết nối -> token phiên


async def kick(tokens: list[str], why: str):
    """Đóng các kết nối WS đang dùng những token này (vd bị đăng nhập ở máy khác)."""
    tokens = set(tokens)
    for ws, tok in list(ws_tokens.items()):
        if tok in tokens:
            clients.pop(ws, None)
            ws_tokens.pop(ws, None)
            try:
                await ws.close(code=4001, reason=why)
            except Exception:
                pass


async def _send(ws: WebSocket, msg: dict):
    try:
        await asyncio.wait_for(ws.send_json(msg), timeout=2)
    except Exception:
        clients.pop(ws, None)  # khách chậm hoặc đã đóng


async def broadcaster():
    """Mỗi 0.5 giây hỏi MT5 một lần rồi gửi cho tất cả khách (không hỏi riêng từng người)."""
    log = logging.getLogger("ws")
    was_down = False
    while True:
        await asyncio.sleep(PUSH_SEC)
        if not clients:
            continue
        subs = {s for s in clients.values() if s}
        try:
            snap = await asyncio.to_thread(client.snapshot, subs)
            if was_down:
                log.info("MT5 hoạt động lại")
            was_down = False
        except MT5Error as e:
            if not was_down:
                log.warning("Tạm dừng đẩy giá: %s", e)
                await asyncio.gather(*(_send(ws, {"type": "status", "mt5": "down"}) for ws in list(clients)))
            was_down = True
            continue
        except Exception:
            log.exception("Lỗi khi đọc giá")
            continue
        sends = []
        for ws, sub in list(clients.items()):
            msg = {"type": "tick", "q": snap["q"]}
            if sub:
                key = f"{sub[0]}|{sub[1]}"
                if key in snap["bars"]:
                    msg["key"], msg["bars"] = key, snap["bars"][key]
            sends.append(_send(ws, msg))
        await asyncio.gather(*sends)


async def daily_recheck():
    """Mỗi ngày kiểm tra lại toàn bộ khách (nguồn Exness); ai hết điều kiện thì đá ra."""
    log = logging.getLogger("recheck")
    await asyncio.sleep(int(os.getenv("RECHECK_FIRST_SEC", "3600")))
    while True:
        n_bad = 0
        for m in await asyncio.to_thread(db.members):
            if m["source"] != "exness" or not m["eligible"]:
                continue
            try:
                r = await exness.check(m["email"])
            except ExnessError as e:
                log.warning("Bỏ qua lượt kiểm tra hôm nay: %s", e)
                break
            await asyncio.to_thread(db.save_member, m["email"], eligible=r.ok, reason=r.reason, source="exness",
                                    client_uid=r.client_uid, volume_lots=r.volume_lots)
            if not r.ok:
                n_bad += 1
                await kick(await asyncio.to_thread(db.revoke_email, m["email"], "ineligible"), "ineligible")
            await asyncio.sleep(1)
        log.info("Kiểm tra lại xong, %d khách hết điều kiện", n_bad)
        await asyncio.sleep(86400)


@asynccontextmanager
async def lifespan(app):
    global exness
    log = logging.getLogger("app")
    log.info("Mã: %s", SYMBOLS)
    log.info("Kiểm tra Exness: %s · email thử: %d", "BẬT" if exness_enabled() else "TẮT", len(test_emails()))
    client.status()  # thử kết nối MT5 ngay khi bật
    tasks = [asyncio.create_task(broadcaster()), asyncio.create_task(asyncio.to_thread(client.warmup))]
    if exness_enabled():
        exness = ExnessClient()
        tasks.append(asyncio.create_task(daily_recheck()))
    yield
    for t in tasks:
        t.cancel()
    if exness:
        await exness.close()
    client.close()


app = FastAPI(title="KN Trading Chart API", lifespan=lifespan, docs_url=None, redoc_url=None)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in os.getenv("ALLOWED_ORIGINS", "").split(",") if o.strip()],
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Authorization"],
)


@app.get("/api/health")
def health():
    return {"ok": True, **client.status(), "symbols": list(SYMBOLS)}


# ================= đăng nhập =================
AUTH_MSG = {
    "kicked": "Tài khoản đã đăng nhập ở máy khác.",
    "expired": "Phiên đăng nhập đã hết hạn, mời đăng nhập lại.",
    "ineligible": "Tài khoản không còn đủ điều kiện xem chart.",
    "admin": "Tài khoản đã được quản trị viên đăng xuất.",
    "invalid": "Mời đăng nhập lại.",
}


def client_ip(request: Request) -> str:
    # Sau Cloudflare Tunnel, địa chỉ thật của khách nằm ở header này
    return request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "")


def bearer(request: Request) -> str:
    h = request.headers.get("authorization", "")
    return h[7:].strip() if h.lower().startswith("bearer ") else ""


def require_session(request: Request) -> str:
    s = db.check(bearer(request))
    if s.status != "ok":
        raise HTTPException(401, {"code": s.status, "message": AUTH_MSG.get(s.status, AUTH_MSG["invalid"])})
    return s.email


class LoginIn(BaseModel):
    email: str


@app.post("/api/login")
async def login(body: LoginIn, request: Request):
    log = logging.getLogger("login")
    email = body.email.strip().lower()[:200]
    if not EMAIL_RE.match(email):
        return {"ok": False, "reason": "Email chưa đúng định dạng."}
    ip = client_ip(request)
    if not login_limit.allow(ip):
        raise HTTPException(429, "Thử quá nhiều lần, đợi 10 phút rồi thử lại.")

    if email in test_emails():
        ok, reason, source, uid, lots = True, "", "test", "", 0.0
    elif not exness_enabled():
        log.info("Từ chối %s (đang chạy thử, không có trong TEST_EMAILS)", email)
        return {"ok": False, "reason": "Hệ thống đang chạy thử, email này chưa được mở quyền."}
    else:
        try:
            r = await exness.check(email)
        except ExnessError as e:
            log.warning("Không kiểm tra được %s: %s", email, e)
            raise HTTPException(503, "Chưa kiểm tra được tài khoản lúc này, thử lại sau ít phút.")
        ok, reason, source, uid, lots = r.ok, r.reason, "exness", r.client_uid, r.volume_lots

    await asyncio.to_thread(db.save_member, email, eligible=ok, reason=reason, source=source,
                            client_uid=uid, volume_lots=lots, login=ok)
    log.info("%s %s (%s, %.2f lot)", "Cho vào" if ok else "Từ chối", email, source, lots)
    if not ok:
        return {"ok": False, "reason": reason}
    token, old = await asyncio.to_thread(db.new_session, email, ip, request.headers.get("user-agent", ""))
    await kick(old, "kicked")
    return {"ok": True, "token": token, "email": email}


@app.get("/api/me")
def me(email: str = Depends(require_session)):
    return {"ok": True, "email": email}


@app.post("/api/logout")
async def logout(request: Request):
    tok = bearer(request)
    if tok:
        await asyncio.to_thread(db.revoke, tok, "logout")
        await kick([tok], "logout")
    return {"ok": True}


# ================= quản trị =================
# Mật khẩu ở ADMIN_PASSWORD trong .env; để trống = tắt trang quản trị.
admin_tokens: dict[str, float] = {}  # token -> hết hạn (mất khi tắt máy chủ, đăng nhập lại là được)
admin_limit = RateLimit(5, 600)
ADMIN_HOURS = 12


def require_admin(request: Request):
    tok = bearer(request)
    exp = admin_tokens.get(tok) if tok else None
    if not exp or exp < time.time():
        admin_tokens.pop(tok, None)
        raise HTTPException(401, "Mời đăng nhập quản trị.")


class AdminLoginIn(BaseModel):
    password: str


@app.post("/api/admin/login")
def admin_login(body: AdminLoginIn, request: Request):
    pw = os.getenv("ADMIN_PASSWORD", "")
    if not pw:
        raise HTTPException(403, "Trang quản trị đang tắt. Điền ADMIN_PASSWORD trong server\\.env rồi bật lại máy chủ.")
    if not admin_limit.allow(client_ip(request)):
        raise HTTPException(429, "Sai quá nhiều lần, đợi 10 phút rồi thử lại.")
    if not secrets.compare_digest(body.password.encode(), pw.encode()):
        logging.getLogger("admin").warning("Sai mật khẩu quản trị từ %s", client_ip(request))
        raise HTTPException(401, "Sai mật khẩu.")
    now = time.time()
    for t, e in list(admin_tokens.items()):
        if e < now:
            admin_tokens.pop(t, None)
    tok = secrets.token_urlsafe(32)
    admin_tokens[tok] = now + ADMIN_HOURS * 3600
    return {"ok": True, "token": tok}


def _members_view() -> dict:
    members = db.members()
    active = db.active_sessions()
    online_tokens = set(ws_tokens.values())
    now = int(time.time())
    for m in members:
        s = active.get(m["email"])
        m["session"] = {k: s[k] for k in ("created", "ip", "ua")} if s else None
        m["online"] = bool(s and s["token"] in online_tokens)
    start_day = now - (now + 7 * 3600) % 86400  # 0h giờ Việt Nam hôm nay
    return {
        "members": members,
        "stats": {
            "total": len(members),
            "eligible": sum(1 for m in members if m["eligible"]),
            "online": sum(1 for m in members if m["online"]),
            "logins_today": db.logins_since(start_day),
        },
        "config": {"exness_check": exness_enabled(), "min_lots": float(os.getenv("MIN_LOTS", "0.1")),
                   "lookback_days": int(os.getenv("LOOKBACK_DAYS", "7"))},
        "now": now,
    }


@app.get("/api/admin/members", dependencies=[Depends(require_admin)])
async def admin_members():
    return await asyncio.to_thread(_members_view)


@app.get("/api/admin/members.csv", dependencies=[Depends(require_admin)])
async def admin_csv():
    v = await asyncio.to_thread(_members_view)
    buf = io.StringIO()
    w = csv.writer(buf)
    fmt_t = lambda t: datetime.fromtimestamp(t, VN_TZ).strftime("%Y-%m-%d %H:%M") if t else ""
    w.writerow(["Email", "Đủ điều kiện", "Lý do", "Nguồn", "Lot gần nhất", "Client UID",
                "Lần đầu", "Kiểm tra lần cuối", "Đăng nhập lần cuối", "Đang xem", "IP phiên"])
    for m in v["members"]:
        w.writerow([m["email"], "Có" if m["eligible"] else "Không", m["reason"], m["source"], m["volume_lots"],
                    m["client_uid"], fmt_t(m["first_seen"]), fmt_t(m["checked_at"]), fmt_t(m["last_login"]),
                    "Có" if m["online"] else "", (m["session"] or {}).get("ip", "")])
    name = f"khach-{datetime.now(VN_TZ):%Y%m%d-%H%M}.csv"
    return Response("﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


class KickIn(BaseModel):
    email: str


@app.post("/api/admin/kick", dependencies=[Depends(require_admin)])
async def admin_kick(body: KickIn):
    email = body.email.strip().lower()
    toks = await asyncio.to_thread(db.revoke_email, email, "admin")
    await kick(toks, "admin")
    logging.getLogger("admin").info("Quản trị đăng xuất %s (%d phiên)", email, len(toks))
    return {"ok": True, "sessions": len(toks)}


@app.get("/api/bars")
def bars(
    symbol: str = Query(..., max_length=20),
    tf: str = Query(..., max_length=4),
    count: int = Query(600, ge=10, le=5000),
    _email: str = Depends(require_session),
):
    symbol = symbol.upper()
    if symbol not in SYMBOLS:
        raise HTTPException(400, f"Mã không hỗ trợ: {symbol}")
    if tf not in TIMEFRAMES:
        raise HTTPException(400, f"Khung không hỗ trợ: {tf}")
    key = (symbol, tf, count)
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_SEC:
        return hit[1]
    try:
        data = client.bars(symbol, tf, count)
    except MT5Error as e:
        raise HTTPException(503, str(e))
    _cache[key] = (time.time(), data)
    return data


MAX_CLIENTS = int(os.getenv("MAX_CLIENTS", "500"))


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    """Tin đầu tiên khách gửi {"auth": "<token>"}; sau đó gửi {"sub": {"symbol": "XAUUSD", "tf": "4h"}}
    để nhận kèm nến đang chạy của chart mình xem. Token sai/bị đá -> đóng với mã 4001 và lý do."""
    if len(clients) >= MAX_CLIENTS:
        await ws.close(code=1013)
        return
    await ws.accept()
    try:
        first = await asyncio.wait_for(ws.receive_json(), timeout=10)
        tok = str(first.get("auth", "")) if isinstance(first, dict) else ""
    except Exception:
        tok = ""
    s = db.check(tok)
    if s.status != "ok":
        try:
            await ws.close(code=4001, reason=s.status)
        except Exception:
            pass
        return
    ws_tokens[ws] = tok
    clients[ws] = None
    try:
        while True:
            msg = await ws.receive_json()
            sub = msg.get("sub") if isinstance(msg, dict) else None
            if isinstance(sub, dict):
                sym, tf = str(sub.get("symbol", "")).upper(), str(sub.get("tf", ""))
                if sym in SYMBOLS and tf in TIMEFRAMES:
                    clients[ws] = (sym, tf)
    except (WebSocketDisconnect, ValueError, TypeError):
        pass
    finally:
        clients.pop(ws, None)
        ws_tokens.pop(ws, None)


# Phát index.html khi chạy thử trên máy (SERVE_FRONTEND=1)
if os.getenv("SERVE_FRONTEND") == "1":
    INDEX = HERE.parent / "index.html"

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(INDEX)

    @app.get("/admin", include_in_schema=False)
    def admin_page():
        return FileResponse(HERE.parent / "admin.html")
