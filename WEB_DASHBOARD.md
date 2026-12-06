# Web quản trị và panel riêng cho từng kênh

Web chạy cùng tiến trình `python bot.py`, dùng aiohttp đã có trong requirements; không cần npm, build React hay chạy thêm database. Dữ liệu dùng chung Supabase/SQLite và service của bot. Đây là web admin; khách vẫn chọn hàng/mở ticket trong Discord.

## Chạy ở máy local

Trong `.env` thêm/sửa các giá trị không bí mật sau:

```dotenv
WEB_ENABLED=true
WEB_HOST=127.0.0.1
WEB_PORT=8080
WEB_PUBLIC_URL=http://localhost:8080
```

Giữ các token/database/bank đã cấu hình, chạy lại `python bot.py`. Bật Server Members Intent trên Developer Portal như hướng dẫn COMMUNITY.md nếu chưa bật.

Mở `http://localhost:8080`. Trong server Discord, admin chạy `/dashboard`, nhận mã riêng tư và dán vào web. Prefix `!dashboard` gửi mã qua DM. Không cần Discord client secret hay cấu hình OAuth callback.

Mã chỉ dùng một lần, hết hạn sau 5 phút và chỉ cấp quyền server nơi lấy mã. Phiên web kéo dài tối đa 8 giờ, logout/restart bot sẽ yêu cầu đăng nhập lại. Mỗi request API kiểm tra lại quyền Administrator trên Discord; mất quyền hoặc rời server không thể tiếp tục quản trị bằng cookie cũ. Cookie HttpOnly/SameSite Strict; API ghi yêu cầu Origin và CSRF token, có giới hạn thử mã đăng nhập. Không đưa bot token/credential database ra JavaScript.

## Làm đúng ví dụ #acc-lienquan

1. Trong **Thiết lập server**, chọn role nhân viên và kênh log riêng rồi lưu.
2. Trong **Danh mục & panel**, tạo danh mục Acc Liên Quân, chọn kênh đăng #acc-lienquan rồi lưu.
3. Bấm **Thêm mẫu Acc Liên Quân** để tạo hai mục đúng ví dụ (chỉ lưu khi bạn bấm), hoặc thêm thủ công:
   - `Acc reg (tùy độ hiếm)`: loại **Trao đổi qua ticket**, giá từ `35000`, giá đến `90000`.
   - `Acc nhu cầu riêng`: loại **Trao đổi qua ticket**, bỏ trống giá.
4. Xem bản nháp rồi bấm **Đăng / cập nhật panel** để đăng bảng giá.
5. Trong **Thiết lập server**, đăng panel mua hàng ở kênh ticket. Bảng giá sẽ chỉ khách tới kênh đó.

Tạo danh mục khác cho #acc-roblox hoặc kênh khác tương tự. Tối đa 30 danh mục/server, 15 mục/panel. Mục được hiển thị theo thứ tự thêm. Khi chuyển kênh hoặc xóa danh mục, panel cũ ngừng nhận lựa chọn; có thể xóa tin cũ bằng Discord nếu muốn dọn kênh.

### Sản phẩm có giá cố định

Trong **Sản phẩm & kho**, thêm SKU, tên, giá cố định và số hàng thực có thể bán. Sau đó thêm mục trong danh mục, chọn **Sản phẩm có giá cố định** và nhập SKU. Giá luôn lấy từ kho, không nhập giá khoảng cho loại này.

Khách mở ticket từ panel mua hàng rồi bấm **Đặt hàng theo SKU** trong phòng riêng để nhập mã và số lượng, hoặc dùng `/store buy`.

Sau khi trao đổi xong mục giá theo yêu cầu, shop có thể tạo một SKU có giá đã chốt trong kho rồi để khách dùng `/store buy` ngay trong ticket cũ. Mỗi ticket mua hàng gắn tối đa một đơn như luồng trước; không tự lấy giá thấp nhất của khoảng để thu tiền.

Sửa kho dùng **số chênh lệch**: `+5` thêm 5, `-2` giảm 2, `0` giữ nguyên; tránh ghi đè kho khi khách đang mua. Sửa tên/mô tả/giá không đổi snapshot của đơn đã tạo. Web hiển thị kho theo trang 50 sản phẩm.

## Những phần quản trị khác

- **Đơn hàng:** phân trang 10 đơn mỗi trang; xác nhận nhận tiền manual, nhận xử lý và hoàn thành dùng chung transaction/audit với lệnh Discord. Chỉ xác nhận sau khi kiểm tra tiền thật.
- **Lời chào & auto-role:** đọc/ghi cùng service với lệnh Discord, kiểm tra lại role và thứ tự trước khi lưu; thay danh sách role trong một transaction.
- **Thiết lập server:** role nhân viên/kênh log và đăng panel bảo hành hoặc tư vấn chung. Danh mục riêng theo sản phẩm được quản lý trong tab Danh mục & panel.

## Chạy trên host/container

Với cổng ví dụ trong ảnh hosting, cấu hình như sau (thay bằng cổng thật nếu khác):

```dotenv
WEB_ENABLED=true
WEB_HOST=0.0.0.0
WEB_PORT=25051
WEB_PUBLIC_URL=https://TEN-MIEN-HOAC-DIA-CHI-HTTPS-DO-HOST-CAP
```

Hosting reverse proxy chuyển địa chỉ HTTPS này về cổng 25051. `WEB_PUBLIC_URL` phải đúng origin trên thanh địa chỉ, không có path, để Origin/CSRF và cookie hoạt động đúng. Không đổi nó theo header Host/X-Forwarded do khách gửi.

Để đăng nhập qua IP của VPS, đặt `WEB_PUBLIC_URL=http://163.227.231.102:25051` và `WEB_ALLOW_PUBLIC_HTTP=true`, rồi restart bot. Mã đăng nhập và cookie phiên đi qua HTTP không mã hóa. Tùy chọn này mặc định tắt.

Docker Compose mở web ở `127.0.0.1:8090`; đặt `WEB_ENABLED=true`, `WEB_PUBLIC_URL=http://localhost:8090` khi thử cùng máy, hoặc origin HTTPS của proxy khi triển khai. Compose giữ cổng payment 8080 riêng; tránh cấu hình web và payOS cùng một cổng. Host panel chạy trực tiếp `python bot.py` dùng WEB_PORT, nếu bỏ trống thì thử SERVER_PORT/PORT rồi 8080.

Chỉ chạy một instance bot như hiện tại. Web/catalog có log `dashboard.*`, `catalog.*` và audit thay đổi. Mã đăng nhập/cookie không ghi vào log. Đừng tự bật HTTP access logging chứa request body/headers.

## Database và kiểm thử

Bot tạo thêm `catalog_sections`, `catalog_entries` khi load dashboard; PostgreSQL bật RLS/revoke public/anon/authenticated. Không reset sản phẩm hay đơn cũ. SQL độc lập `sql/catalog.sql` dành cho quản trị database nếu tài khoản chạy bot không có quyền tạo bảng. Web không dùng Supabase anon/service role key trên frontend.

`python -m unittest discover -s tests -v` chạy các test hiện có và test mới: single-use/expiry/rate-limit mã đăng nhập, quyền admin, tenant isolation, Origin/CSRF, cookie, catalog giá khoảng, giá thực từ kho và snapshot đơn hàng. PostgreSQL contract tests cần database CI riêng (không dùng Supabase thật).

`python tests/visual_dashboard.py` là kiểm tra trình duyệt tùy chọn trên Windows có Chrome: dùng dữ liệu test và database tạm, không đọc `.env` hay gửi gì lên Discord. Chụp giao diện desktop/mobile và thử đăng nhập/đăng panel qua API giả lập Discord.

Bảng giá đồng bộ giá và kho mỗi 30 giây. Với bảng cũ chưa lưu ID, hãy đăng lại một lần.
