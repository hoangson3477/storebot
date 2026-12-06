# Auto-role và lời chào

## Bật trên Discord

1. Vào Discord Developer Portal → ứng dụng bot → Bot → Privileged Gateway Intents → bật **Server Members Intent**. Code đã bật `intents.members = True`; cả hai phía đều cần bật. Nếu chưa bật trên Portal, Discord có thể từ chối kết nối với `PrivilegedIntentsRequired`.
2. Trong server, cấp bot **Manage Roles** và kéo role cao nhất của bot lên trên các role muốn tự gán. Tại kênh chào, cấp bot **View Channel** và **Send Messages**.
3. Cập nhật code lên host và restart. Log phải có `startup.begin build=...` (phiên bản đang chạy) và `community.loaded members_intent=True`.

Chỉ Administrator được chạy các lệnh cấu hình dưới đây. Lệnh tin nhắn `!` vẫn cần Message Content Intent như trước.

## Auto-role

```text
/autorole add role: @Thành viên
/autorole list
/autorole remove role: @Thành viên
/autorole clear
```

Tối đa 10 role/server, không trùng. Không chấp nhận @everyone, role bot/tích hợp hoặc role có quyền quản trị/kiểm duyệt. Role cần nằm dưới role cao nhất của bot và của người cấu hình (chủ server được bỏ qua giới hạn thứ tự của người cấu hình). Kiểm tra lại quyền khi gán để tránh cấu hình trở nên không an toàn sau khi chỉnh role.

Chỉ áp dụng cho người vào server sau cấu hình, bỏ qua bot. Nếu thành viên đang chờ Membership Screening, bot chờ sự kiện họ hoàn tất duyệt rồi gán role; lời chào vẫn gửi khi vào server. Gán bằng API thêm từng role, không ghi đè danh sách role hiện tại. Bỏ cấu hình không thu hồi role đã gán cho người cũ. Nếu một role lỗi, tiếp tục xử lý các role khác và ghi log.

## Lời chào

```text
/welcome set channel: #chào-mừng message: Chào {member}, mừng bạn đến với {server}! Hiện có {count} thành viên.
/welcome test
/welcome status
/welcome disable
```

Bỏ `message` khi dùng `/welcome set` để dùng mẫu mặc định. Các biến: `{member}` mention người mới, `{username}` tên hiển thị, `{server}` tên server, `{count}` tổng thành viên Discord (gồm cả bot). Dùng `{{` và `}}` để viết ngoặc thường. Template dài tối đa 1500 ký tự, nội dung sau thay biến giới hạn 2000 ký tự. Không hỗ trợ Python expression, format/conversion hoặc truy cập thuộc tính trong template.

Lời chào chỉ cho phép mention thành viên mới, không ping @everyone hay role từ template/tên người dùng. `/welcome test` gửi thật vào kênh đã chọn, dùng người gọi làm thành viên mẫu. `/welcome disable` giữ template/kênh; chạy `/welcome set` để bật lại. Lời chào và auto-role hoạt động độc lập: lỗi gán role không ngăn gửi chào.

Ví dụ prefix:

```text
!autorole add @Thành viên
!autorole list
!welcome set #chào-mừng Chào {member}, mừng bạn đến {server}!
!welcome test
```

## Dữ liệu và phần web sau này

`community_service.py` tách lưu/đọc cấu hình, kiểm tra template khỏi Cog Discord. Dữ liệu nằm trong bảng `community_settings` và `community_auto_roles`, khóa theo `guild_id`, dùng chung adapter PostgreSQL/Supabase hoặc SQLite với store. Các thay đổi cấu hình có audit, không ghi nội dung lời chào vào log/audit. Web sau này có thể gọi chung service sau khi xác thực Discord OAuth và quyền quản lý server; hiện chưa tạo website/API hay mở cấu hình công khai.

Bot tự tạo thêm hai bảng lúc load extension và bật RLS/revoke quyền public, anon, authenticated với PostgreSQL. Nếu tài khoản database không được tạo bảng, admin database chạy `sql/community.sql` và cấp quyền backend cần thiết trước. Không reset các bảng store hiện có.

Các sự kiện log: `community.member_joined`, `autorole.assigned`, `autorole.waiting_for_screening`, `autorole.assignment_failed`, `welcome.sent`, `welcome.join_failed`. Sự kiện tham gia không có hàng đợi bền vững: nếu bot offline hoặc không đọc được cấu hình do database/DNS lỗi, chưa tự phát lại lời chào/gán role bị bỏ lỡ. Sau khi cấu hình, thử bằng `/welcome test` và một tài khoản mới vào server.
