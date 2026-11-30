# Kế hoạch web Chart MT5 cho khách dưới ref

Bản đầy đủ, có sơ đồ và luôn cập nhật: https://claude.ai/artifact/WWrF4BMy7NT5f8e9tVKZPQ

## Tổng quan

Khách hàng Exness dưới ref của tôi vào web để xem chart giá trực tiếp lấy từ MT5. Ai không thuộc ref hoặc chưa đủ điều kiện giao dịch sẽ bị chặn.

Luồng người dùng:

1. Khách nhập email đã dùng để đăng ký Exness.
2. Hệ thống kiểm tra tài khoản có thuộc ref của tôi không và đã giao dịch đủ 0.1 lot trong 7 ngày gần nhất chưa.
3. Đạt thì mở trang chart, gồm danh sách mã, khung thời gian và nến cập nhật từng giây. Không đạt thì báo lý do.

Giao diện hiện có nằm ở `index.html`, đang chạy bằng dữ liệu mô phỏng (`USE_DEMO = true`). Việc còn lại là nối giao diện này với giá MT5 thật và bộ kiểm tra ref.

## Kiến trúc hệ thống

```
[Windows VPS]
  MT5 terminal (Python MetaTrader5)  --giá-->  Máy chủ FastAPI (REST nến lịch sử + WebSocket giá trực tiếp)
                                                   |                         |
                                                   | kiểm tra ref            v
                                                   v                 Cloudflare Tunnel (HTTPS, api.tenban.com)
                                     Exness Partnership API                  |
                                     (ref + khối lượng 7 ngày)               v
                                                   |                 Trình duyệt khách: web chart
                                                   | lưu kết quả     (Cloudflare Pages/Workers)
                                                   v                         |
                                     Supabase (đăng nhập OTP, bảng members) <-- đăng nhập
```

Máy chủ FastAPI trên VPS là trung tâm: đọc giá từ MT5, đẩy giá ra web qua Cloudflare Tunnel và hỏi Exness để biết ai được xem. Supabase giữ đăng nhập và danh sách khách hợp lệ.

## Công nghệ đề xuất

| Phần | Công nghệ | Vì sao |
| --- | --- | --- |
| Giao diện chart | HTML/JS + TradingView Lightweight Charts | Miễn phí (Apache 2.0), nhẹ, chuyên vẽ nến; phải ghi công TradingView |
| Máy lấy giá | Windows VPS + MT5 + Python (thư viện MetaTrader5) | Thư viện chính thức chỉ chạy trên Windows |
| Máy chủ dữ liệu | Python FastAPI trên chính VPS đó: REST trả nến lịch sử, WebSocket đẩy giá trực tiếp | Một máy, một ngôn ngữ |
| Đăng nhập và cơ sở dữ liệu | Supabase (đăng nhập bằng mã gửi email + Postgres) | Có sẵn OTP; gói miễn phí đủ giai đoạn đầu |
| Kiểm tra ref | Exness Partnership API, gọi từ máy chủ | Lấy dữ liệu khách mà không phải vào trang partner thủ công |
| Lưu code | GitHub | Claude Code làm việc trực tiếp với repo |
| Hosting giao diện | Cloudflare (tên miền mua ở Cloudflare) | Miễn phí, HTTPS tự động |

## Lấy dữ liệu thật từ MT5

Dùng thư viện Python MetaTrader5 trên một Windows VPS chạy 24/7. Thư viện này chỉ chạy trên Windows và cần terminal MT5 đang mở.

| Cách | Ưu điểm | Nhược điểm |
| --- | --- | --- |
| A. Python MetaTrader5 trên Windows VPS (khuyên dùng) | Miễn phí, chính chủ, lấy được nến lịch sử và giá từng tick | Phải thuê VPS Windows và cài MT5 tự mở lại khi máy khởi động lại |
| B. EA viết bằng MQL5 gửi giá ra máy chủ qua WebRequest | Không cần Python | Viết và gỡ lỗi MQL5 khó hơn, vẫn cần máy Windows |
| C. MT5 trên Linux qua Wine (mt5linux) | VPS Linux rẻ hơn | Hay lỗi, không hợp với người mới |
| D. Dịch vụ MT5 trên cloud của bên thứ ba | Không phải tự quản lý VPS | Trả phí hằng tháng, phụ thuộc bên ngoài |

Tài khoản MT5 trên VPS chỉ dùng để đọc giá, không đặt lệnh; tài khoản demo Exness là đủ. Tên mã trên Exness có thể kèm hậu tố theo loại tài khoản, cần kiểm tra đúng tên trong MT5 trước khi cấu hình.

## Chỉ cho khách dưới ref vào xem

Thêm bước gửi mã 6 số về email, vì nếu chỉ hỏi email thì ai biết email của khách khác cũng vào được.

1. Khách nhập email, Supabase gửi mã OTP về email đó.
2. Khách nhập đúng mã. Máy chủ gọi Exness Partnership API để kiểm tra email thuộc ref và khối lượng giao dịch 7 ngày.
3. Đạt thì lưu vào bảng `members` (email, trạng thái, lần kiểm tra cuối) và cấp phiên đăng nhập. WebSocket giá chỉ nhận kết nối có phiên hợp lệ.
4. Mỗi ngày kiểm tra lại toàn bộ; ai hết điều kiện thì tự khóa.

Exness Partnership API: đăng nhập bằng email và mật khẩu tài khoản partner tại `/api/auth` để nhận JWT. Danh sách endpoint ở https://my.exnessaffiliates.com/api/schema/ . Cần đăng nhập schema để tìm đúng endpoint báo cáo khách hàng trước khi code.

Phương án dự phòng: xuất danh sách khách từ Partner Area ra CSV rồi tải lên trang quản trị (cập nhật bằng tay).

## Đưa web lên mạng

1. Mua tên miền (ví dụ `tenban.com`) tại Cloudflare. Đuôi .vn thì mua tại nhà đăng ký Việt Nam.
2. Thuê Windows VPS từ 2 GB RAM, cài MT5, đăng nhập tài khoản lấy giá và cài Python.
3. Chạy máy chủ FastAPI dưới dạng dịch vụ tự khởi động cùng Windows.
4. Đưa máy chủ ra Internet có HTTPS qua Cloudflare Tunnel tại `api.tenban.com` (không cần mở cổng hay tự cài SSL).
5. Đẩy code giao diện lên GitHub, nối với Cloudflare để web chạy ở `tenban.com`.
6. Tạo dự án Supabase và bật đăng nhập bằng mã email.

Chi phí ước tính (kiểm tra lại giá khi mua):

| Khoản | Ước tính |
| --- | --- |
| Tên miền .com | khoảng 10–15 USD/năm |
| Windows VPS 2–4 GB RAM | khoảng 10–30 USD/tháng |
| Cloudflare, Supabase | 0 USD ở gói miễn phí lúc đầu |

## Lộ trình làm với Claude Code

1. Giao diện: `index.html` đã có; đổi tên thương hiệu và danh sách mã.
2. Máy chủ dữ liệu MT5 trên VPS (prompt bên dưới).
3. Đăng nhập OTP và kiểm tra ref (prompt bên dưới).
4. Đưa lên mạng theo phần "Đưa web lên mạng".
5. Cho vài khách dùng thử một tuần, sửa lỗi, rồi mở cho tất cả.

Prompt cho giai đoạn 2:

```text
Tôi có Windows VPS đã cài MT5 và đăng nhập tài khoản Exness. Hãy viết máy chủ Python FastAPI dùng thư viện MetaTrader5:
- GET /api/bars?symbol=XAUUSD&tf=4h trả về 600 nến [{time,open,high,low,close,volume}], time là giây UTC (tf giống TFS trong index.html)
- WebSocket /ws đẩy giá bid mới nhất của các mã mỗi 500ms
- Danh sách mã và thông tin đăng nhập MT5 đọc từ file .env, không ghi cứng
- Tự kết nối lại MT5 khi mất kết nối
- Sửa index.html để dùng API này khi USE_DEMO = false
- Hướng dẫn từng bước cài đặt và chạy nó như dịch vụ Windows
Lập kế hoạch trước rồi mới code. Tôi là người mới, hãy giải thích bằng tiếng Việt.
```

Prompt cho giai đoạn 3:

```text
Thêm đăng nhập cho web chart: khách nhập email Exness, Supabase gửi mã OTP. Sau khi xác minh, máy chủ gọi Exness Partnership API kiểm tra email thuộc ref của tôi và đã giao dịch ≥ 0.1 lot trong 7 ngày. Lưu kết quả vào bảng members, kiểm tra lại mỗi ngày. WebSocket giá chỉ nhận người có phiên hợp lệ. Mật khẩu partner để trong .env. Trước khi code, hãy cùng tôi mở schema API tại my.exnessaffiliates.com/api/schema để chọn đúng endpoint.
```

## Lưu ý

- Không ghi mật khẩu partner Exness hay MT5 vào code hoặc GitHub. Chỉ để trong file `.env` trên máy chủ (và thêm `.env` vào `.gitignore`).
- Dùng tên, logo và hình ảnh riêng, không sao chép nhận diện của trang khác.
- Đọc điều khoản chương trình partner của Exness về việc dùng dữ liệu khách và hiển thị lại giá của sàn trên web.
- Lightweight Charts yêu cầu ghi TradingView là tác giả. Logo trên chart đã ẩn; dòng ghi công + link ở chân trang phải giữ.
- Tên thương hiệu: KN TRADING CHART.
- Giữ câu cảnh báo rủi ro và câu "không phải lời khuyên đầu tư" trên mọi trang.

## Câu hỏi cần chốt trước giai đoạn 2

- [ ] Sàn có chắc là Exness không?
- [ ] Tên thương hiệu và tên miền là gì?
- [ ] Cần những mã và khung thời gian nào?
- [ ] Điều kiện vào xem giữ mức 0.1 lot trong 7 ngày hay đổi?
- [ ] Có cần chỉ báo, công cụ vẽ hay tín hiệu ngoài những gì đang có không?
- [ ] Ngân sách hằng tháng là bao nhiêu?
