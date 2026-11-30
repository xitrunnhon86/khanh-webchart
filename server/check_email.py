"""Thử tra 1 email trên Exness Partnership API.

Dùng (trong thư mục WEB CHART):
    server\\.venv\\Scripts\\python.exe server\\check_email.py email.khach@vidu.com
"""
import asyncio
import logging
import sys
from pathlib import Path

from dotenv import load_dotenv

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
load_dotenv(HERE / ".env")
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

from exness_client import ExnessClient, ExnessError  # noqa: E402


async def main(email: str):
    ex = ExnessClient()
    try:
        r = await ex.check(email)
        print()
        print("Email        :", email)
        print("Đủ điều kiện :", "CÓ" if r.ok else "KHÔNG")
        if r.reason:
            print("Lý do        :", r.reason)
        if r.client_uid:
            print("Client UID   :", r.client_uid)
            print("Số tài khoản :", len(r.accounts or []))
            print(f"Lot {ex.days} ngày   : {r.volume_lots}")
    except ExnessError as e:
        print("LỖI:", e)
    finally:
        await ex.close()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(1)
    asyncio.run(main(sys.argv[1]))
