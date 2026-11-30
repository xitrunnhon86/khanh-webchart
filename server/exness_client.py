"""Kết nối Exness Partnership API: kiểm tra email có thuộc ref không và khối lượng giao dịch gần đây.

Tài liệu: my.exnessaffiliates.com/api/schema/
- POST /api/v2/auth/                {login, password} -> {token}; gửi kèm header "Authorization: JWT <token>"
- POST /api/partner/affiliation/    {email} -> {affiliation, accounts, client_uid}
- GET  /api/reports/rewards/        lọc client_uid + reward_date_from/to -> các dòng có volume_lots
"""
import asyncio
import logging
import os
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import httpx

log = logging.getLogger("exness")
BASE = "https://my.exnessaffiliates.com"


class ExnessError(Exception):
    pass


class _OwnDNS(httpx.AsyncBaseTransport):
    """Tra địa chỉ trang Exness qua DNS riêng (vd 1.1.1.1) thay vì DNS nhà mạng (nhà mạng VN chặn trang đối tác).
    Chỉ ảnh hưởng chương trình này, không đổi cài đặt máy. Vẫn kiểm tra chứng chỉ HTTPS đúng tên trang."""

    def __init__(self, nameservers: list[str]):
        import dns.asyncresolver
        self._res = dns.asyncresolver.Resolver(configure=False)
        self._res.nameservers = nameservers
        self._res.lifetime = 5
        self._cache: dict[str, tuple[float, str]] = {}
        self._inner = httpx.AsyncHTTPTransport()

    async def _ip(self, host: str) -> str | None:
        hit = self._cache.get(host)
        if hit and hit[0] > time.time():
            return hit[1]
        ip = None
        try:  # 1) DNS thường qua 1.1.1.1 / 8.8.8.8
            ans = await self._res.resolve(host, "A")
            ip = ans[0].to_text()
        except Exception as e:
            log.warning("DNS riêng (UDP) không tra được %s: %s", host, type(e).__name__)
        if not ip:  # 2) dự phòng: DNS qua HTTPS của Cloudflare (nhà mạng khó chặn)
            try:
                async with httpx.AsyncClient(timeout=6) as c:
                    r = await c.get("https://1.1.1.1/dns-query", params={"name": host, "type": "A"},
                                    headers={"accept": "application/dns-json"})
                    ip = next((a["data"] for a in r.json().get("Answer", []) if a.get("type") == 1), None)
            except Exception as e:
                log.warning("DNS qua HTTPS không tra được %s: %s", host, type(e).__name__)
        if not ip:
            log.warning("Dùng DNS của máy cho %s (có thể bị nhà mạng chặn)", host)
            return None
        log.info("Địa chỉ %s = %s", host, ip)
        self._cache[host] = (time.time() + 600, ip)
        return ip

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        ip = await self._ip(host)
        if ip:
            request.url = request.url.copy_with(host=ip)
            request.extensions = {**request.extensions, "sni_hostname": host}
        try:
            return await self._inner.handle_async_request(request)
        except httpx.HTTPError as e:
            log.warning("Kết nối %s (%s) lỗi: %s %s", host, ip or "DNS máy", type(e).__name__, e)
            self._cache.pop(host, None)
            raise

    async def aclose(self):
        await self._inner.aclose()


@dataclass
class CheckResult:
    ok: bool
    reason: str = ""
    client_uid: str = ""
    accounts: list | None = None
    volume_lots: float = 0.0


class ExnessClient:
    def __init__(self, login: str | None = None, password: str | None = None,
                 min_lots: float | None = None, days: int | None = None):
        self.login = login if login is not None else os.getenv("EXNESS_PARTNER_LOGIN", "")
        self.password = password if password is not None else os.getenv("EXNESS_PARTNER_PASSWORD", "")
        self.min_lots = min_lots if min_lots is not None else float(os.getenv("MIN_LOTS", "0.1"))
        self.days = days if days is not None else int(os.getenv("LOOKBACK_DAYS", "7"))
        self._token = ""
        self._auth_lock = asyncio.Lock()
        dns_servers = [s.strip() for s in os.getenv("EXNESS_DNS", "1.1.1.1,8.8.8.8").split(",") if s.strip()]
        self._http = httpx.AsyncClient(base_url=BASE, timeout=20,
                                       transport=_OwnDNS(dns_servers) if dns_servers else None,
                                       headers={"Accept": "application/json", "User-Agent": "kn-trading-chart/1.0"})

    async def close(self):
        await self._http.aclose()

    # ---------- đăng nhập ----------
    async def _auth(self):
        if not self.login or not self.password:
            raise ExnessError("Chưa điền EXNESS_PARTNER_LOGIN / EXNESS_PARTNER_PASSWORD trong .env")
        try:
            r = await self._http.post("/api/v2/auth/", json={"login": self.login, "password": self.password})
        except httpx.HTTPError as e:
            raise ExnessError(f"Không kết nối được tới Exness ({type(e).__name__}). Kiểm tra mạng.") from None
        if r.status_code != 200:
            raise ExnessError(f"Đăng nhập Exness partner thất bại (HTTP {r.status_code})")
        self._token = r.json()["token"]
        log.info("Đã đăng nhập Exness Partnership API")

    async def _call(self, method: str, path: str, **kw) -> dict:
        """Gọi API, tự đăng nhập lại khi token hết hạn, chờ rồi thử lại khi bị giới hạn tốc độ (429)."""
        for attempt in range(4):
            if not self._token:
                async with self._auth_lock:
                    if not self._token:
                        await self._auth()
            try:
                r = await self._http.request(method, path, headers={"Authorization": f"JWT {self._token}"}, **kw)
            except httpx.HTTPError as e:
                raise ExnessError(f"Không kết nối được tới Exness ({type(e).__name__}). Kiểm tra mạng.") from None
            if r.status_code == 401:
                self._token = ""
                continue
            if r.status_code == 429:
                await asyncio.sleep(2 ** attempt * 2)
                continue
            if r.status_code >= 400:
                raise ExnessError(f"Exness API {path} lỗi HTTP {r.status_code}: {r.text[:200]}")
            return r.json()
        raise ExnessError(f"Exness API {path} không phản hồi sau nhiều lần thử")

    # ---------- tra cứu ----------
    async def affiliation(self, email: str) -> dict:
        return await self._call("POST", "/api/partner/affiliation/", json={"email": email})

    async def volume_lots(self, client_uid: str, days: int) -> float:
        today = datetime.now(timezone.utc).date()
        params = {
            "client_uid": client_uid,
            "reward_date_from": (today - timedelta(days=days)).isoformat(),
            "reward_date_to": today.isoformat(),
            "limit": 500,
            "offset": 0,
        }
        total = 0.0
        while True:
            data = await self._call("GET", "/api/reports/rewards/", params=params)
            rows = data.get("data") or []
            total += sum(float(x.get("volume_lots") or 0) for x in rows)
            if len(rows) < params["limit"]:
                return total
            params["offset"] += params["limit"]

    async def check(self, email: str) -> CheckResult:
        """Đủ điều kiện = thuộc ref + đã giao dịch ≥ min_lots trong `days` ngày gần nhất."""
        a = await self.affiliation(email.strip().lower())
        if not a.get("affiliation"):
            return CheckResult(False, "Email này chưa được đăng ký dưới link giới thiệu của chúng tôi.")
        uid = str(a.get("client_uid") or "")
        lots = await self.volume_lots(uid, self.days) if uid else 0.0
        res = CheckResult(True, "", uid, a.get("accounts") or [], round(lots, 2))
        if self.min_lots > 0 and lots < self.min_lots:
            res.ok = False
            res.reason = (f"Tài khoản chưa đủ {self.min_lots:g} lot giao dịch trong {self.days} ngày gần nhất "
                          f"(hiện có {lots:.2f} lot).")
        return res
