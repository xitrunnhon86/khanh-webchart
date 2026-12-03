# Tiến độ KN TRADING CHART

> Mở phiên Claude mới: nói "Đọc TIEN-DO.md rồi làm tiếp". File này là điểm bắt đầu; KE-HOACH.md là kế hoạch gốc.

## Người dùng
- Người mới, không rành code. Giải thích tiếng Việt, ngắn, từng bước; mỗi lần chỉ giao 1 việc phải tự làm.
- Trong giai đoạn đã duyệt: cứ làm, chạy thử, commit rồi báo. Hỏi trước khi sang giai đoạn mới hoặc đổi giao diện.
- Mật khẩu chỉ để trong `server/.env` (không commit, không mở đọc, không bảo dán vào chat).
- Git: `C:\Program Files\Git\cmd\git.exe` (chưa có trong PATH). Commit sau mỗi bước chạy được.
- GitHub: https://github.com/xitrunnhon86/khanh-webchart (nhánh main, remote `origin`; push lần đầu 2026-12-03).
  Kho đang CÔNG KHAI lúc push; đã khuyên người dùng chuyển sang riêng tư.

## Đã xong — Giai đoạn 1: giá thật từ MT5 (chạy trên máy người dùng)
- `server/main.py` (FastAPI): `GET /api/bars?symbol=&tf=&count=`, `GET /api/health`, WebSocket `/ws` đẩy giá 0.5s (+2 nến cuối của mã/khung khách đang xem, gửi `{"sub":{"symbol","tf"}}`).
- `server/mt5_client.py`: tự kết nối lại, khóa có hạn giờ, nạp sẵn lịch sử mọi mã × khung khi khởi động (lần đầu ~2–3 phút, sau ~15s; lúc đó máy chủ đứng vì thư viện MT5 giữ GIL).
- Mã: XAUUSD→XAUUSDm, BTCUSD→BTCUSDm, EURUSD→EURUSDm, GBPUSD→GBPUSDm, USDJPY→USDJPYm, US30→US30m (tài khoản demo Exness-MT5Trial17, giờ máy chủ = UTC).
- Khung: 1m 3m 5m 15m 30m 1h 4h 8h 12h 1D 1W.
- `index.html`: mở qua máy chủ = giá thật; mở file trực tiếp = mô phỏng. Đăng nhập vẫn là DEMO (`USE_DEMO_LOGIN = true`).
- Thương hiệu: KN TRADING CHART. Logo TradingView trên chart đã ẩn, dòng ghi công ở chân trang PHẢI giữ (giấy phép).
- Thanh công cụ: yêu thích ★, cảnh báo giá 🔔 (chỉ khi trang mở), ẩn/hiện chỉ báo, chép kịch bản, chụp chart, đặt lại, co giá, về nến mới, toàn màn hình.
- Chạy thử: mở MT5 → `powershell -ExecutionPolicy Bypass -File server\start-server.ps1` → http://localhost:8000
- Tự khởi động trên VPS: `server\install-autostart.ps1` (Task Scheduler lúc đăng nhập + Autologon), xem `server/HUONG-DAN.md`.

## Đang làm — Giai đoạn 2: chỉ khách dưới ref được vào
Quyết định của người dùng:
- KHÔNG gửi mã OTP. Chỉ cần nhập email, email thuộc ref là vào (đã báo rủi ro: biết email khách là vào được).
- Mỗi tài khoản chỉ 1 máy: đăng nhập máy khác thì máy cũ bị đá ra ("Tài khoản đã đăng nhập ở máy khác").
- Bỏ Supabase; lưu members + phiên trong SQLite trên máy chủ.
- Điều kiện mặc định 0.1 lot / 7 ngày (`MIN_LOTS`, `LOOKBACK_DAYS` trong .env).

Exness Partnership API (schema đã lưu ở `exness-api.json`, không commit):
- `POST /api/v2/auth/` {login,password} → {token}; header `Authorization: JWT <token>`
- `POST /api/partner/affiliation/` {email} → {affiliation, accounts, client_uid}
- `GET /api/reports/rewards/?client_uid=&reward_date_from=&reward_date_to=` → data[].volume_lots

Đã viết: `server/exness_client.py`, lệnh thử `server/check_email.py <email>`.

**Đã xong 2026-12-03 (bước 2, 3, 4 cũ):**
- `server/auth.py`: SQLite `server/data/members.db` (không commit) — bảng members + sessions. Phiên 30 ngày.
  Đăng nhập máy mới → phiên cũ đánh dấu `kicked`. Giới hạn 10 lần thử/10 phút/IP (`LOGIN_PER_10MIN`).
- `main.py`: `POST /api/login {email}`, `GET /api/me`, `POST /api/logout`; `/api/bars` cần header `Authorization: Bearer <token>`;
  `/ws` tin đầu phải là `{"auth": token}`, sai/bị đá → đóng mã 4001, lý do `kicked|expired|ineligible|invalid|logout`.
  Lấy IP khách từ header `cf-connecting-ip` (sau Cloudflare Tunnel).
- `.env`: `EXNESS_CHECK=0` (máy VN) chỉ cho email trong `TEST_EMAILS`; `=1` hỏi Exness thật. Đã thêm 2 dòng này vào .env của người dùng, TEST_EMAILS còn trống.
- Kiểm tra lại mỗi ngày (chỉ khi EXNESS_CHECK=1): khách nguồn exness hết điều kiện → thu hồi phiên + đá WS. Lượt đầu sau 1 giờ (`RECHECK_FIRST_SEC`).
- Web: mở file trực tiếp vẫn là demo (giá + đăng nhập giả, hiện dòng "Bản demo"); qua máy chủ = đăng nhập thật, token lưu `vc_token`.
  Bị đá → về trang đăng nhập kèm lý do, email điền sẵn.
- Đã thử bằng MT5 giả: đăng nhập, email ngoài danh sách, bị đá khi máy khác vào, đăng nhập lại, đăng xuất, giới hạn số lần — đều đúng.

**Người dùng chọn CÁCH A (2026-11-30):** làm tiếp trên máy, thuê VPS sau.
Khi chạy thử trên máy: thêm `TEST_EMAILS=` trong .env (danh sách email cho qua, bỏ qua Exness) + biến bật/tắt
kiểm tra Exness thật (vd `EXNESS_CHECK=0`). Lên VPS ngoài VN thì bật Exness thật và chạy lại check_email.py
với email khách thật để xác nhận số lot 7 ngày.

**Bước tiếp theo:**
1. (Hoãn tới khi có VPS) Xác nhận check_email.py với email khách thật.
   Người dùng lo ngại an toàn tài khoản IB: đã giải thích code chỉ đọc; khuyên bật 2FA cho rút tiền/đổi ví;
   phương án thay thế là tải CSV thủ công.
2. ✅ (2026-12-03) Người dùng đã điền 1 email vào TEST_EMAILS; chạy với MT5 thật: đăng nhập được, email lạ bị từ chối,
   giá 6 mã nhảy trực tiếp, không lỗi.
3. Trang quản trị — ĐANG DỞ, người dùng bảo "làm sau" (2026-12-03).
   Đã xong phía máy chủ (chưa thử): `ADMIN_PASSWORD` trong .env (trống = tắt), `POST /api/admin/login`,
   `GET /api/admin/members` (khách + thống kê + đang xem), `GET /api/admin/members.csv`, `POST /api/admin/kick {email}`
   (lý do đá "admin"), route `/admin` phát `admin.html`.
   CÒN LẠI: viết `admin.html` (cùng giao diện index), chạy thử, hướng dẫn người dùng đặt mật khẩu.

**Lưu ý mạng:** DNS nhà mạng VN trả `127.0.0.1` cho my.exnessaffiliates.com (bị chặn). Người dùng KHÔNG muốn đổi DNS máy,
nên `exness_client.py` tự tra địa chỉ trang Exness qua 1.1.1.1/8.8.8.8 (`EXNESS_DNS` trong .env), vẫn kiểm tra HTTPS đúng tên.
NHƯNG nhà mạng còn chặn theo tên trang khi bắt tay HTTPS (SNI → bị reset kết nối), nên từ máy ở VN gần như
luôn lỗi ConnectError (chỉ lọt 1 lần may mắn: đăng nhập partner OK, email giả → "chưa đăng ký dưới link").
Kết luận: kiểm tra Exness phải chạy trên VPS ngoài VN (hoặc máy bật VPN như Cloudflare WARP).

## Giao diện mới (2026-12-03)
Người dùng nhờ "làm xịn lên" (dùng skill ui-ux-pro-max + frontend-design). Đã làm, chỉ đổi giao diện, không đổi tính năng:
- Trang đăng nhập: tiêu đề mới, ô email + nút trên một hàng, terminal thu nhỏ chạy thật (nến, vùng mua, đường dự phóng,
  mục tiêu 1/2, vô hiệu, dữ liệu minh họa), 4 ô tính năng, trạng thái thị trường + giờ VN.
- Terminal: giá sống cạnh tên mã (nháy xanh/đỏ khi đổi), tên đầy đủ của mã, vàng là màu "đang chọn" duy nhất (bỏ xanh dương),
  chip chỉ báo gọn hơn, bảng nổi dạng kính mờ, bỏ emoji làm biểu tượng, chữ hoa toàn bộ trong bảng → chữ thường.
- Điện thoại: nút ≥44px, chú thích chart tự xuống dòng, không cuộn ngang.
- Hệ thiết kế ghi ở đầu khối `<style>` trong index.html.
- Đợt 2 (người dùng dặn GIỮ NGUYÊN mọi chức năng cũ, chỉ thêm): bảng giá 6 mã ở thanh dưới (bấm để đổi mã),
  chữ chìm "MÃ khung" trên nền chart, vòng tải khi đổi mã/khung, thanh lời/lỗ (1R, MT1, MT2) trong bảng kịch bản.
  Đã đối chiếu: không mất nút/ID/hàm nào so với bản cũ; đã thử đủ 6 mã, 11 khung, 9 lớp, công cụ vẽ, yêu thích,
  cảnh báo, chép kịch bản, tua nến, đóng/mở bảng.

- Sau đó người dùng hỏi "tên KN TRADING CHART đâu rồi": đã sửa, tên luôn hiện trên thanh trên ở máy tính
  (chỉ ẩn trên điện thoại như bản gốc). Vừa 1 hàng ở 1280px và 1440px.

## Giai đoạn 3 (đang chuẩn bị): đưa lên mạng
Kế hoạch: tên miền mua ở Cloudflare, giao diện host trên Cloudflare Pages (miễn phí), VPS Windows ở nước ngoài
(Singapore, ≥2 nhân/4GB) chạy MT5 + máy chủ, nối qua Cloudflare Tunnel.

**Tình hình tên miền (2026-12-03):** người dùng đang mua trên Cloudflare (đã có tài khoản Cloudflare).
- `kntrading.com` ĐÃ CÓ NGƯỜI KHÁC MUA (từ 2003, hạn 2027) — đừng gợi ý lại. Người dùng suýt "Kết nối tên miền" với nó
  (màn hình đó chỉ dành cho tên miền đã sở hữu; muốn mua phải vào Domain Registration → Register Domains).
- Cloudflare báo giá: kntrading.org 8.50$ (gia hạn 11.20$), kntrading.app 8.20$ (gia hạn 14.20$), kntrading.io 32$ (đắt).
- Tra RDAP thấy còn trống lúc đó: kntradingchart.com, knchart.com, kntradingvn.com, kntradechart.com, knchartvip.com.
- Đã khuyên: `kntrading.app` (gọn) hoặc `kntradingchart.com` (.com quen, rẻ đều). CHỜ người dùng mua và báo tên.

**Địa chỉ dự kiến** (người dùng thích kiểu `vip.thangnosd.com/chart/` của người khác):
- `vip.<tên miền>` (hoặc `/chart/`) = trang chart cho khách; `api.<tên miền>` = máy chủ giá MT5; tên miền gốc để trống
  hoặc làm trang giới thiệu/link mở tài khoản Exness. Tên miền con tạo miễn phí trên Cloudflare.
- Khi có tên miền: sửa `API_BASE` trong index.html (đang là 'https://api.ten-mien-cua-ban.com'), ALLOWED_ORIGINS trong .env.

**Đã loại:** Railway (chỉ chạy Linux, không chạy được MT5). Không dùng các dịch vụ host Linux cho máy chủ giá.

**Bước tiếp:** (1) người dùng mua tên miền; (2) gợi ý nhà cho thuê VPS Windows + cấu hình/giá, người dùng thuê;
(3) Claude viết hướng dẫn cài VPS từng bước, Cloudflare Tunnel, đưa index.html lên Pages; (4) bật EXNESS_CHECK=1,
thử check_email.py với email khách thật.

## Ý tưởng sau này
Chỉ báo: VGT, Biên, Plan ngày, Scalping, PK RSI, VP ngày; cảnh báo giá gửi qua Telegram; bỏ số lẻ BTCUSD/US30 cho thanh giá gọn (người dùng chưa chốt).
