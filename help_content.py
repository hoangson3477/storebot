"""Shared in-Discord usage guide; no database or AI calls."""
import discord


SECTIONS = {
    "dashboard": ("Web quản trị & panel theo kênh", (
        "`/dashboard` — admin lấy mã đăng nhập một lần (5 phút), nhập tại web đã cấu hình.\n"
        "Trên web: **Thiết lập server** → chọn nhân viên/log, panel ticket, kênh Queue & Feedback; "
        "**Danh mục & panel** → chọn kênh đăng bảng giá, thêm từng mục và bấm **Đăng / cập nhật panel**.\n"
        "Mỗi danh mục có một panel bảng giá riêng để khách xem giá rồi mở ticket trao đổi.\n"
        "Web cần bật WEB_ENABLED=true trên host. Xem WEB_DASHBOARD.md; localhost dùng thử được, "
        "đăng nhập trên Internet cần HTTPS."
    )),
    "community": ("Auto-role và lời chào", (
        "**Admin:** `/autorole add role: @Thành viên` tự gán role khi có người mới vào; tối đa 10 role.\n"
        "`/autorole list`, `/autorole remove role: @Thành viên`, `/autorole clear` để quản lý.\n"
        "`/welcome set channel: #chào-mừng message: Chào {member} đến {server}!`\n"
        "Biến: `{member}` (mention), `{username}`, `{server}`, `{count}`.\n"
        "`/welcome test` gửi thử; `/welcome status` xem cấu hình; `/welcome disable` tắt lời chào.\n"
        "Cần bật **Server Members Intent** trong Discord Developer Portal. Bot cần Manage Roles "
        "và role bot cao hơn role tự gán; cần View Channel/Send Messages tại kênh chào. "
        "Không áp dụng cho bot hoặc gán role quản trị. Thành viên chờ duyệt được gán sau khi duyệt xong."
    )),
    "setup": ("Setup server bằng AI", (
        "`/setup describe: Xây server bán tài khoản game, có hỗ trợ và kênh nhân viên`\n"
        "Hoặc `!setup Xây server học tập có phòng Toán, Văn, Anh và phòng voice`\n"
        "Cần **Administrator**; bot cần **Manage Channels** và **Manage Roles**. "
        "Mô tả 10–2000 ký tự, mỗi server chờ 60 giây giữa các yêu cầu.\n"
        "AI Gemini gửi bản xem trước → đọc file → bấm **Xác nhận tạo** trong 3 phút. "
        "Bot tạo kênh/role mới; sau đó bạn gán role nhân viên cho người phù hợp."
    )),
    "customer": ("Khách mua hàng", (
        "1. Xem bảng giá tại các kênh danh mục của shop.\n"
        "2. Vào kênh mua hàng, bấm **Tạo ticket mua hàng** để mở kênh riêng với nhân viên.\n"
        "3. Nhắn nhu cầu của bạn; nhân viên sẽ tạo đơn, gửi mã QR chuyển khoản (kèm mã đơn 6 ký tự).\n"
        "4. Chuyển khoản xong báo trong ticket; nhân viên nhận tiền sẽ đưa đơn vào hàng đợi (`!order queue`).\n"
        "5. Nhận hàng xong, bấm nút **Đánh giá đơn hàng** để gửi feedback lên kênh uy tín của shop."
    )),
    "staff": ("Nhân viên / chủ shop", (
        "Cần role nhân viên đã cấu hình hoặc **Administrator**.\n"
        "`!order new <tên đơn>` — tạo đơn mới trong ticket, tự sinh mã 6 ký tự và đổi tên kênh.\n"
        "`!order <mã> <giá>` — tạo QR VietQR cho đơn (VD: `!order A7K9M2 45k`, `1.5m`).\n"
        "`!order <mã> claim` — xác nhận đã nhận tiền & đưa vào bảng Queue.\n"
        "`!order <mã> feedback` — hoàn thành đơn & gửi nút đánh giá cho khách.\n"
        "`!order <mã> cancel` — hủy đơn. `!order queue` — xem hàng đợi hiện tại.\n"
        "Nút **Đóng ticket** (hoặc `!store ticketclose`) sẽ xuất transcript HTML gửi kênh log và xóa kênh."
    )),
    "admin": ("Cấu hình lần đầu", (
        "1. Tạo role nhân viên và kênh log riêng: tắt **View Channel** cho @everyone "
        "và các role ngoài nhân viên; cho bot xem kênh, gửi tin, nhúng liên kết và đính kèm file.\n"
        "2. `/store configure staff_role: @Nhân viên log_channel: #log-store`.\n"
        "3. `/store ticketpanel kind: sales channel: #mua-hàng category: Tickets` — tạo panel mở ticket.\n"
        "4. `/order_setup queue_channel: #queue feedback_channel: #feedback` — đặt kênh hàng đợi & đánh giá.\n"
        "Chế độ QR cần cấu hình `BANK_BIN`, `BANK_ACCOUNT`, `BANK_ACCOUNT_NAME` trong môi trường chạy bot."
    )),
    "tickets": ("Panel và ticket mua hàng riêng", (
        "**Admin:** `/store configure` chọn nhân viên/kênh log; `/order_setup` chọn kênh Queue/Feedback.\n"
        "`/store ticketpanel kind: sales channel: #mua-hàng category: Tickets` — đăng panel mua hàng.\n"
        "`/store ticketpanel kind: warranty channel: #bảo-hành category: Tickets` — panel bảo hành.\n"
        "**Khách:** bấm panel → mở kênh riêng → trao đổi nhu cầu để nhân viên tạo đơn `!order new` và gửi QR.\n"
        "**Đóng ticket:** bấm nút **Đóng ticket** hoặc `/store ticketclose` → bot lưu transcript `.html` "
        "vào kênh log rồi xóa kênh ticket."
    )),
}


def build_staff_help():
    embed = discord.Embed(
        title="Hướng dẫn nhân viên shop",
        description="Quy trình xử lý đơn trực tiếp trong ticket bằng lệnh `!order`.",
        color=discord.Color.blurple(),
    )
    embed.add_field(name="1. Tạo đơn & báo giá QR trong ticket", value=(
        "`!order new nicho 3m` — tạo đơn mới, tự sinh mã 6 ký tự và đổi tên kênh thành `order-nicho-3m`.\n"
        "`!order A7K9M2 45k` — tạo mã QR VietQR (hỗ trợ `45k`, `1.5m`, `1tr`, `50000`).\n"
        "`!order A7K9M2` — xem lại chi tiết và trạng thái đơn."
    ), inline=False)
    embed.add_field(name="2. Nhận tiền, Queue & Feedback", value=(
        "`!order A7K9M2 claim` — xác nhận đã nhận tiền, đưa đơn vào bảng hàng đợi (Queue).\n"
        "`!order queue` — xem danh sách đơn đang chờ xử lý.\n"
        "`!order A7K9M2 feedback` — đánh dấu xong đơn và gửi nút cho khách đánh giá.\n"
        "`!order A7K9M2 cancel` — hủy đơn nếu chưa hoàn thành."
    ), inline=False)
    embed.add_field(name="3. Đóng ticket & xuất transcript", value=(
        "Bấm nút **Đóng ticket** trong kênh (hoặc gõ `!store ticketclose`).\n"
        "Bot tự xuất file lịch sử `.html` gửi vào kênh log rồi xóa kênh ticket."
    ), inline=False)
    embed.set_footer(text="Thay A7K9M2 bằng mã đơn 6 ký tự thực tế của từng giao dịch.")
    return embed


def build_help(topic="all"):
    embed = discord.Embed(title="Hướng dẫn sử dụng bot", color=discord.Color.blurple())
    embed.description = (
        "Dùng `/help topic: setup`, `store`, `staff`, `admin`, `community` hoặc `dashboard` để xem từng phần.\n"
        "Lệnh `/` chọn tham số trong Discord; `[...]` là tùy chọn. "
        "Các lệnh store dùng trong server."
    )
    keys = {"all": tuple(SECTIONS), "store": ("customer", "staff", "admin", "tickets")}.get(topic, (topic,))
    for key in keys:
        title, content = SECTIONS[key]
        embed.add_field(name=title, value=content, inline=False)
    embed.add_field(name="Dùng lệnh tin nhắn !", value=(
        "`!staff help` — hướng dẫn nhân viên quy trình `!order`.\n"
        "`!order new <tên đơn>` · `!order <mã> 45k` · `!order <mã> claim` · `!order <mã> feedback`\n"
        "`!order queue` — xem hàng đợi xử lý đơn.\n"
        "Lệnh `!` cần bật Message Content Intent cho bot."
    ), inline=False)
    embed.set_footer(text="Mã trong ví dụ chỉ minh họa. Dùng mã đơn thực tế của bạn.")
    return embed
