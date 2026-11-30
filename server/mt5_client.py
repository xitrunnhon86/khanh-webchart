"""Kết nối MT5: tự kết nối lại khi rớt, đọc nến và giá.

Thư viện MetaTrader5 không an toàn khi nhiều luồng gọi cùng lúc,
nên mọi lệnh gọi MT5 đều đi qua một khóa (_lock).
"""
import logging
import os
import threading
import time
from contextlib import contextmanager

import MetaTrader5 as mt5

log = logging.getLogger("mt5")
LOCK_TIMEOUT = 15  # giây chờ tối đa khi MT5 đang bận

# Khung thời gian: tên trên web (giống TFS trong index.html) -> (hằng số MT5, số giây)
TIMEFRAMES = {
    "1m": (mt5.TIMEFRAME_M1, 60),
    "3m": (mt5.TIMEFRAME_M3, 180),
    "5m": (mt5.TIMEFRAME_M5, 300),
    "15m": (mt5.TIMEFRAME_M15, 900),
    "30m": (mt5.TIMEFRAME_M30, 1800),
    "1h": (mt5.TIMEFRAME_H1, 3600),
    "4h": (mt5.TIMEFRAME_H4, 14400),
    "8h": (mt5.TIMEFRAME_H8, 28800),
    "12h": (mt5.TIMEFRAME_H12, 43200),
    "1D": (mt5.TIMEFRAME_D1, 86400),
    "1W": (mt5.TIMEFRAME_W1, 604800),
}


class MT5Error(Exception):
    pass


class MT5Client:
    def __init__(self, symbols: dict[str, str], tz_offset: int = 0):
        self.symbols = symbols          # "XAUUSD" -> "XAUUSDm"
        self.tz_offset = tz_offset      # giờ máy chủ - UTC (giây)
        self._lock = threading.Lock()
        self._ok = False
        self._next_try = 0.0
        self._day_open: dict[str, tuple[float, float]] = {}  # mã -> (lúc lấy, giá mở cửa ngày)

    # ---------- kết nối ----------
    def _connect(self) -> bool:
        kw = {}
        if os.getenv("MT5_PATH"):
            kw["path"] = os.getenv("MT5_PATH")
        login = os.getenv("MT5_LOGIN", "").strip()
        if login:
            kw.update(login=int(login),
                      password=os.getenv("MT5_PASSWORD", ""),
                      server=os.getenv("MT5_SERVER", ""))
        mt5.shutdown()
        if not mt5.initialize(**kw):
            log.warning("Không kết nối được MT5: %s", mt5.last_error())
            return False
        for name in self.symbols.values():
            if not mt5.symbol_select(name, True):
                log.warning("Không bật được mã %s trong MT5", name)
        info = mt5.account_info()
        log.info("Đã kết nối MT5 (%s)", info.server if info else "?")
        return True

    def _ensure(self):
        """Gọi bên trong _lock. Kiểm tra kết nối, rớt thì thử lại (tối đa 1 lần / 5 giây)."""
        if self._ok:
            t = mt5.terminal_info()
            if t is not None and t.connected:
                return
            log.warning("MT5 mất kết nối, đang thử lại…")
            self._ok = False
        if time.time() < self._next_try:
            raise MT5Error("MT5 chưa sẵn sàng")
        self._ok = self._connect()
        if not self._ok:
            self._next_try = time.time() + 5
            raise MT5Error("MT5 chưa sẵn sàng")

    @contextmanager
    def _locked(self, timeout: float = LOCK_TIMEOUT):
        """Chờ tối đa `timeout` giây. MT5 đang bận (vd: tải lịch sử) thì báo lỗi ngay, không treo cả máy chủ."""
        if not self._lock.acquire(timeout=timeout):
            raise MT5Error("MT5 đang bận, thử lại sau")
        try:
            yield
        finally:
            self._lock.release()

    def status(self) -> dict:
        try:
            with self._locked():
                self._ensure()
                return {"mt5": "ok"}
        except MT5Error as e:
            return {"mt5": "down", "detail": str(e)}

    def warmup(self, count: int = 600):
        """Nạp sẵn lịch sử mọi mã × mọi khung khi khởi động, để khách không phải chờ MT5 tải lần đầu."""
        t0 = time.time()
        for sym in self.symbols:
            for tf in TIMEFRAMES:
                try:
                    with self._locked(timeout=300):
                        self._ensure()
                        self._rates(sym, tf, count)
                except MT5Error as e:
                    log.warning("Nạp sẵn %s %s lỗi: %s", sym, tf, e)
        log.info("Đã nạp sẵn lịch sử nến (%.1f giây)", time.time() - t0)

    def close(self):
        with self._lock:
            mt5.shutdown()
            self._ok = False

    # ---------- dữ liệu ----------
    def _rates(self, symbol: str, tf: str, count: int) -> list[dict]:
        """Gọi bên trong _lock."""
        name = self.symbols[symbol]
        rates = mt5.copy_rates_from_pos(name, TIMEFRAMES[tf][0], 0, count)
        if rates is None:
            err = mt5.last_error()
            self._ok = False  # lần sau kiểm tra lại kết nối
            raise MT5Error(f"Không lấy được nến {name} {tf}: {err}")
        off = self.tz_offset
        return [
            {
                "time": int(r["time"]) - off,
                "open": float(r["open"]),
                "high": float(r["high"]),
                "low": float(r["low"]),
                "close": float(r["close"]),
                "volume": int(r["tick_volume"]),
            }
            for r in rates
        ]

    def bars(self, symbol: str, tf: str, count: int = 600) -> list[dict]:
        with self._locked():
            self._ensure()
            return self._rates(symbol, tf, count)

    def snapshot(self, subs: set[tuple[str, str]]) -> dict:
        """Giá mới nhất của mọi mã + 2 nến cuối của các cặp (mã, khung) đang có người xem."""
        quotes, bars = {}, {}
        with self._locked(timeout=2):
            self._ensure()
            for web, name in self.symbols.items():
                t = mt5.symbol_info_tick(name)
                if t is None or not t.bid:
                    continue
                if web not in self._day_open or time.time() - self._day_open[web][0] > 60:
                    d = mt5.copy_rates_from_pos(name, mt5.TIMEFRAME_D1, 0, 1)
                    if d is not None and len(d):
                        self._day_open[web] = (time.time(), float(d[0]["open"]))
                quotes[web] = {
                    "bid": t.bid,
                    "ask": t.ask,
                    "time": int(t.time) - self.tz_offset,
                    "dayOpen": self._day_open.get(web, (0, t.bid))[1],
                }
            for sym, tf in subs:
                try:
                    bars[f"{sym}|{tf}"] = self._rates(sym, tf, 2)
                except MT5Error:
                    self._ok = True  # lỗi riêng một mã, không coi là rớt kết nối
        return {"q": quotes, "bars": bars}
