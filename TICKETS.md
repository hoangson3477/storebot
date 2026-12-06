# Panel mở kênh mua hàng / bảo hành trước khi đặt đơn

Luồng chính: khách bấm panel → bot tạo một kênh riêng → trao đổi với nhân viên → tạo đơn/QR trong kênh khi khách muốn mua. Mở ticket không trừ kho và không tạo yêu cầu thanh toán.

Cập nhật code và restart bot; log bản này có `startup.begin build=2026.11.24-ticket-panels-1`.

Cấu hình role nhân viên và kênh log riêng bằng `/store configure`, sau đó:

```text
/store ticketpanel kind: sales channel: #mua-hàng category: Tickets
/store ticketpanel kind: warranty channel: #bảo-hành category: Tickets
```

Hai loại có thể dùng chung hoặc khác category. `channel` là kênh công khai đăng panel; `category` là nơi bot tạo kênh riêng mới. Bot cần View Channel, Send Messages, Embed Links, Read Message History tại kênh panel; thêm Manage Channels, Manage Roles, Attach Files tại category. Quyền ticket giới hạn khách mở/nhân viên/bot, admin Discord vẫn xem được.

Bot lưu kênh/category/message của mỗi loại. Chạy `/store ticketpanel kind: sales` hoặc `warranty` lần sau sẽ sửa panel tại kênh đã lưu, không cần chỉ lại kênh. Nếu tin nhắn panel bị xóa, lệnh đăng lại. Panel cũ sau khi chuyển kênh không mở ticket mới. Các nút hoạt động lại sau khi bot restart.

Mỗi khách có một ticket đang mở cho mỗi loại; bấm lại trả đường dẫn cũ. Đóng ticket rồi có thể mở ticket mới. Nhân viên đóng bằng nút hoặc `/store ticketclose`; giữ lại lịch sử. Ticket chưa có đơn/bảo hành đóng được ngay, ticket có đơn đang chờ/xử lý phải hoàn thành hoặc hủy đơn trước.

Trong ticket mua hàng, khách dùng `/store products` để xem và `/store buy` để tạo đơn. Bot gắn đơn vào ticket này, gửi QR tại đây, và tiếp tục dùng các lệnh paid/process/complete có sẵn. Một ticket mua hàng gắn tối đa một đơn. Nhân viên không tạo đơn dưới danh tính của khách bằng `/store buy`. Trong ticket bảo hành, khách gửi mã đơn và mô tả lỗi; không tạo đơn mua mới tại đây.

Hai bảng mới `ticket_panels` và `ticket_rooms` được tạo tự động lúc load store; PostgreSQL bật RLS/revoke quyền public như các bảng store. Có SQL độc lập `sql/ticket_panels.sql` nếu cần quản trị database chạy trước. Không sửa cấu trúc/xóa bảng `tickets` cũ.

`/store panel` vẫn đăng catalog sản phẩm như trước; `/store ticketsetup` giữ luồng ticket cho đơn hàng tạo ngoài ticket. Phần dưới mô tả luồng cũ này.

---

# Panel và ticket mua hàng

1. Admin chạy `/store configure staff_role: @Nhân viên log_channel: #log-store` (kênh log riêng).
2. Tạo category dành cho mua hàng. Cho bot Manage Channels, Manage Roles, View Channel, Send Messages, Embed Links, Attach Files và Read Message History. Chạy `/store ticketpanel kind: sales channel: #ticket category: Tickets`.
3. Thêm sản phẩm bằng `/store add`, đăng bảng giá bằng `/store panel` hoặc từ dashboard.
4. Khách vào kênh có panel `sales`, bấm **Tạo ticket mua hàng**, rồi bấm **Đặt hàng theo SKU** trong phòng riêng để nhập SKU và số lượng. Bot gửi QR trong ticket.
5. Khách bấm **Tôi đã chuyển tiền** để báo nhân viên. Đây là lời báo của khách, không xác nhận tiền thật. Nhân viên kiểm tra ngân hàng rồi dùng `/store paid code: <mã 6 ký tự>`; tiếp theo `/store process`, giao hàng và `/store complete` với cùng mã đơn.
6. Nhân viên bấm **Đóng ticket** hoặc dùng `/store ticketclose` trong ticket. Chỉ đóng khi đơn đã hoàn thành, đã hủy hoặc hết hạn. Bot khóa gửi tin của khách và giữ lịch sử; không tự xóa kênh hay hoàn tiền.

`/store ticket code: <mã>` trả lại ticket đã có hoặc tạo ticket cho một đơn còn hoạt động. Không tạo đơn/QR chuyển khoản mới. Nếu kênh mở bị xóa ngoài bot, lệnh có thể tạo lại ticket. Ticket đã đóng không tự mở lại.

Các lệnh đều có dạng tin nhắn tương ứng: `!store panel`, `!store ticketsetup <category_id>`, `!store ticket K7RM4X`, `!store ticketclose`.

Ticket lưu trong database và các nút được đăng ký lại khi bot khởi động. Thông báo thay đổi trạng thái đơn được gửi thêm vào ticket. Admin Discord vẫn có quyền xem theo cơ chế Administrator. Bot kiểm tra lại quyền trước khi gửi thông tin vào ticket.

Nếu tạo ticket lỗi, đơn vẫn được giữ và khách nhận QR riêng như trước. Sửa quyền/cấu hình rồi dùng `/store ticket`, tránh đặt hoặc chuyển tiền lần nữa. Hạn thanh toán manual hiện tại là 24 giờ; hàng vẫn được giữ sau hạn đến khi nhân viên xác nhận hoặc hủy.

## Database

Bot tự tạo thêm hai bảng `ticket_settings` và `tickets` khi load store, bằng tài khoản database đang chạy bot; với PostgreSQL bật RLS và thu hồi quyền public/anon/authenticated. Không sửa/xóa đơn và sản phẩm cũ. Nếu tài khoản không có quyền tạo bảng, quản trị database chạy `sql/tickets.sql` trước khi khởi động.

Các bảng giá đã lưu ID tin nhắn sẽ được cập nhật tự động. Với bảng cũ chưa lưu ID, hãy đăng lại.
