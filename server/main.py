"""Máy chủ dữ liệu VIP Chart: đọc giá từ MT5, phục vụ cho web chart.

Chạy thử:  .venv\\Scripts\\python.exe -m uvicorn main:app --port 8000
"""
import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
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


@asynccontextmanager
async def lifespan(app):
    logging.getLogger("app").info("Mã: %s", SYMBOLS)
    client.status()  # thử kết nối MT5 ngay khi bật
    yield
    client.close()


app = FastAPI(title="VIP Chart API", lifespan=lifespan, docs_url=None, redoc_url=None)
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


# Phát index.html khi chạy thử trên máy (SERVE_FRONTEND=1)
if os.getenv("SERVE_FRONTEND") == "1":
    INDEX = HERE.parent / "index.html"

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(INDEX)
