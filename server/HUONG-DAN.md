# Máy chủ giá MT5 — hướng dẫn chạy

## Chạy thử trên máy (đang dùng)

1. Mở MT5 và đăng nhập tài khoản demo.
2. Trong thư mục `WEB CHART`, chạy:
   ```powershell
   powershell -ExecutionPolicy Bypass -File server\start-server.ps1
   ```
3. Mở http://localhost:8000 để xem chart giá thật.
   Mở thẳng file `index.html` (bấm đúp) thì sẽ thấy giá mô phỏng như cũ.

Nhật ký máy chủ nằm ở `server\logs\`.

**Lần chạy đầu tiên trên máy mới sẽ chậm 2–3 phút**: máy chủ nạp sẵn lịch sử nến của mọi mã × mọi khung
(MT5 phải tải từ sàn về). Trong lúc đó web chưa tải được chart, chờ thấy dòng
"Đã nạp sẵn lịch sử nến" trong nhật ký là xong. Những lần sau chỉ mất khoảng 15 giây.

## Đăng nhập khách

- Trên máy ở VN (Exness bị nhà mạng chặn): để `EXNESS_CHECK=0` trong `server\.env`, rồi ghi các email
  được vào xem ở dòng `TEST_EMAILS=` (cách nhau bằng dấu phẩy). Email khác sẽ bị từ chối.
- Trên VPS ngoài VN: đổi `EXNESS_CHECK=1` để hỏi Exness thật (thuộc ref + đủ lot). Email trong `TEST_EMAILS` vẫn vào luôn.
- Mỗi email chỉ xem trên 1 máy: đăng nhập máy khác thì máy cũ bị đẩy ra.
- Danh sách khách và phiên đăng nhập lưu ở `server\data\members.db` (không đưa lên GitHub). Xóa file này = mọi người phải đăng nhập lại.
- Sửa `.env` xong phải tắt/bật lại máy chủ mới có tác dụng.

## Địa chỉ máy chủ cung cấp

| Địa chỉ | Trả về |
|---|---|
| `/api/health` | Tình trạng: `"mt5":"ok"` là đang lấy được giá |
| `POST /api/login` `{email}` | `{ok, token}` hoặc `{ok:false, reason}` |
| `/api/bars?symbol=XAUUSD&tf=4h&count=600` | Nến lịch sử, `time` là giây UTC (cần header `Authorization: Bearer <token>`) |
| `/ws` (WebSocket) | Tin đầu gửi `{"auth": token}`; sau đó nhận giá mỗi 0.5 giây + 2 nến cuối của chart đang xem |

## Cài lên Windows VPS (làm ở giai đoạn đưa lên mạng)

1. Cài Python 3.12, Git, MT5 Exness; đăng nhập MT5, tích **Save password**.
2. Lấy code về VPS, rồi trong thư mục `WEB CHART`:
   ```powershell
   python -m venv server\.venv
   server\.venv\Scripts\python.exe -m pip install -r server\requirements.txt
   Copy-Item server\.env.example server\.env
   ```
3. Mở `server\.env` bằng Notepad, tự điền `MT5_LOGIN`, `MT5_PASSWORD`, `MT5_SERVER`
   (để máy chủ tự đăng nhập lại MT5 khi rớt). Đổi `SERVE_FRONTEND=0`.
4. Đăng ký tự chạy:
   ```powershell
   powershell -ExecutionPolicy Bypass -File server\install-autostart.ps1
   ```
5. Bật **tự đăng nhập Windows** trên VPS (công cụ Autologon của Microsoft Sysinternals),
   để sau khi VPS khởi động lại thì Windows tự đăng nhập → MT5 và máy chủ tự chạy.

### Vì sao dùng "Task Scheduler lúc đăng nhập" thay vì Windows Service?
Thư viện MetaTrader5 cần nói chuyện với cửa sổ MT5 đang mở trong phiên đăng nhập của người dùng.
Windows Service chạy ở phiên riêng không có màn hình, MT5 hay lỗi ở đó. Chạy lúc đăng nhập +
tự đăng nhập Windows cho kết quả giống service (tự bật khi khởi động lại) mà ổn định hơn.
