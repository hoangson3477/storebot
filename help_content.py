"""Shared in-Discord usage guide; no database or AI calls."""
import discord


SECTIONS = {
    "dashboard": ("Web quản trị & panel theo kênh", (
        "`/dashboard` — admin lấy mã đăng nhập một lần (5 phút), nhập tại web đã cấu hình.\n"
        "Trên web: **Thiết lập server** → chọn nhân viên/log; **Danh mục & panel** → chọn kênh đăng bảng giá, "
        "thêm từng mục và bấm **Đăng / cập nhật panel**. Mỗi danh mục có một panel riêng.\n"
        "Mục **Trao đổi qua ticket** có thể để khoảng giá như 35.000–90.000đ hoặc không có giá; "
        "khách mở ticket ở kênh mua hàng. Mục **Giá cố định** liên kết SKU trong kho, "
        "cho đặt số lượng/QR sau khi mở ticket.\n"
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
        "`/store products [page]` — xem sản phẩm và mã SKU.\n"
        "`/store buy sku: KEY quantity: 1` — đặt trong ticket mua hàng, nhận QR riêng.\n"
        "`/store orders [page]` — xem đơn của bạn.\n"
        "`/store order code: K7RM4X` — xem chi tiết đơn.\n"
        "`/store payment code: K7RM4X` — lấy lại QR của đơn.\n"
        "`/store cancel code: K7RM4X` — hủy đơn chưa thanh toán.\n"
        "**Chuyển khoản thủ công:** quét QR, giữ đúng số tiền và nội dung mã 6 ký tự. "
        "Người bán kiểm tra tiền về rồi xác nhận; bot không tự kiểm tra tài khoản ngân hàng. "
        "Nếu đã chuyển tiền, liên hệ người bán để kiểm tra trước khi hủy hoặc đặt lại."
    )),
    "staff": ("Nhân viên / chủ shop", (
        "Cần role nhân viên đã cấu hình hoặc **Administrator**.\n"
        "`/store add sku: KEY price: 50000 stock: 10 name: Key game` — thêm sản phẩm; giá VND.\n"
        "`/store edit sku: KEY stock_delta: 5` — thêm 5 vào tồn kho; số âm để giảm. "
        "Có thể dùng `price` đổi giá, `active` bật/tắt bán.\n"
        "`/store panel [page]` — đăng bảng giá tại kênh hiện tại.\n"
        "`/store allorders [page]` — xem đơn toàn shop.\n"
        "Sau khi kiểm tra tiền thật: `/store paid code: K7RM4X` → "
        "`/store process code: K7RM4X` → giao hàng → `/store complete code: K7RM4X`.\n"
        "`/store revenue` — xem tổng tiền và đơn hoàn thành."
    )),
    "admin": ("Cấu hình lần đầu", (
        "1. Tạo role nhân viên và kênh log riêng: tắt **View Channel** cho @everyone "
        "và các role ngoài nhân viên; cho bot xem kênh, gửi tin và **Embed Links**.\n"
        "2. `/store configure staff_role: @Nhân viên log_channel: #log-store`.\n"
        "3. Thêm sản phẩm bằng `/store add`, rồi đăng `/store panel` ở kênh bán hàng.\n"
        "Chế độ QR thủ công cần cấu hình `PAYMENT_PROVIDER=manual`, `BANK_BIN`, "
        "`BANK_ACCOUNT`, `BANK_ACCOUNT_NAME` trong môi trường chạy bot, rồi khởi động lại.\n"
        "`/store resolve code: <mã đơn> note: <lý do>` — admin xử lý đơn lỗi quá hạn "
        "sau khi kiểm tra chắc chắn chưa nhận tiền."
    )),
    "tickets": ("Panel và ticket mua hàng riêng", (
        "**Admin:** `/store configure` chọn nhân viên/kênh log.\n"
        "`/store ticketpanel kind: sales channel: #mua-hàng category: Tickets` — đăng panel mua hàng.\n"
        "`/store ticketpanel kind: warranty channel: #bảo-hành category: Tickets` — panel bảo hành.\n"
        "Sau đó chỉ cần `/store ticketpanel kind: sales` hoặc `warranty` để cập nhật tại kênh đã lưu.\n"
        "**Khách:** bấm panel → mở kênh riêng, chưa tạo đơn hay thanh toán. "
        "Dùng `/store products`, `/store buy` trong ticket mua hàng để tạo đơn và QR tại đó.\n"
        "Ticket bảo hành: gửi mã đơn và vấn đề cho nhân viên. Bấm lại panel trả về ticket đang mở.\n"
        "`/store panel` vẫn là catalog sản phẩm. Nhân viên dùng paid → process → complete; "
        "Đóng ticket hoặc `/store ticketclose` để khóa và giữ lịch sử. Đơn đang xử lý phải kết thúc trước khi đóng."
    )),
}


def build_staff_help():
    embed = discord.Embed(
        title="Hướng dẫn nhân viên shop",
        description="Thay `K7RM4X` bằng mã chuyển khoản 6 ký tự hoặc mã đơn dạng số. "
                    "Thay `KEY` bằng mã sản phẩm (SKU).",
        color=discord.Color.blurple(),
    )
    embed.add_field(name="Tra cứu đơn và ticket", value=(
        "`!store allorders 1` — xem trang 1 của toàn shop. Đổi số để xem trang khác.\n"
        "`!store order K7RM4X` — xem số tiền, nội dung chuyển khoản và trạng thái.\n"
        "`!store ticket K7RM4X` — mở hoặc lấy lại kênh riêng của đơn."
    ), inline=False)
    embed.add_field(name="Xử lý đơn chuyển khoản thủ công", value=(
        "Khi khách báo đã chuyển hoặc đến hạn, bot giữ hàng ở trạng thái **Cần đối soát**.\n"
        "1. Kiểm tra tài khoản nhận, số tiền và mã trong nội dung chuyển khoản.\n"
        "2. `!store paid K7RM4X` — xác nhận khi đã nhận đủ tiền.\n"
        "3. `!store process K7RM4X` — nhận xử lý và giao hàng.\n"
        "4. `!store complete K7RM4X` — đánh dấu đã giao xong.\n"
        "Nếu đã xác minh chưa nhận tiền và cần hủy, dùng `!store cancel K7RM4X` để trả kho.\n"
        "`!store ticketclose` — gõ trong ticket sau khi xử lý xong để khóa kênh và giữ lịch sử."
    ), inline=False)
    embed.add_field(name="Kho hàng và panel", value=(
        '`!store add KEY 50000 10 "Key game"` — thêm 10 sản phẩm, giá 50.000đ mỗi sản phẩm.\n'
        "`!store edit KEY 55000 5` — đổi giá thành 55.000đ và cộng 5 vào kho.\n"
        "`/store edit sku: KEY stock_delta: -2` — giảm 2, giữ giá hiện tại.\n"
        "`!store products 1` — xem hàng. `!store panel 1` — đăng bảng hàng tại kênh hiện tại.\n"
        "`!store revenue` — xem doanh thu."
    ), inline=False)
    embed.set_footer(text="Bot gửi kết quả tra cứu đơn qua DM. Dùng /store để nhận phản hồi riêng ngay trong Discord.")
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
        "`!staff help` — hướng dẫn nhân viên xử lý đơn, ticket và kho.\n"
        '`!store products` · `!store buy KEY 1` · `!store paid K7RM4X`\n'
        '`!store add KEY 50000 10 "Key game" "Mô tả sản phẩm"`\n'
        "Tham số có khoảng trắng đặt trong dấu nháy kép. Lệnh đơn hàng gửi qua DM; "
        "bật nhận DM từ server hoặc dùng `/` để nhận phản hồi riêng. "
        "Lệnh `!` cần bật Message Content Intent cho bot."
    ), inline=False)
    embed.set_footer(text="Mã trong ví dụ chỉ minh họa. Dùng SKU và mã đơn thực tế của bạn.")
    return embed
