"""Máy chủ dữ liệu KN Trading Chart: đọc giá từ MT5, phục vụ cho web chart.

Chạy thử:  .venv\\Scripts\\python.exe -m uvicorn main:app --port 8000
"""
import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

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

# Bộ nhớ đệm ngắn để nhiều người mở cùng chart không hỏi MT5 liên tục
_cache: dict[tuple, tuple[float, list]] = {}
CACHE_SEC = 1.0


PUSH_SEC = 0.5
clients: dict[WebSocket, tuple[str, str] | None] = {}  # kết nối -> (mã, khung) đang xem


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


@asynccontextmanager
async def lifespan(app):
    logging.getLogger("app").info("Mã: %s", SYMBOLS)
    client.status()  # thử kết nối MT5 ngay khi bật
    task = asyncio.create_task(broadcaster())
    warm = asyncio.create_task(asyncio.to_thread(client.warmup))
    yield
    task.cancel()
    warm.cancel()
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


@app.get("/api/bars")
def bars(
    symbol: str = Query(..., max_length=20),
    tf: str = Query(..., max_length=4),
    count: int = Query(600, ge=10, le=5000),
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
    """Khách gửi {"sub": {"symbol": "XAUUSD", "tf": "4h"}} để nhận kèm nến đang chạy của chart mình xem."""
    if len(clients) >= MAX_CLIENTS:
        await ws.close(code=1013)
        return
    await ws.accept()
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


# Phát index.html khi chạy thử trên máy (SERVE_FRONTEND=1)
if os.getenv("SERVE_FRONTEND") == "1":
    INDEX = HERE.parent / "index.html"

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(INDEX)
