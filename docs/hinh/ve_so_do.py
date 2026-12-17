"""Vẽ các sơ đồ cho báo cáo đồ án (PNG 300 dpi và SVG).

Chạy:  python docs/hinh/ve_so_do.py      (cần matplotlib)
Đơn vị trên hình là milimét; hình rộng 160 mm, vừa khổ A4 khi chèn ở cỡ 100%.
"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib.patches import Circle, Ellipse, FancyBboxPatch, Rectangle

OUT = Path(__file__).parent
WIDTH = 160
GREY, DARK = "#eeeeee", "#d4d4d4"

plt.rcParams.update(
    {
        "font.family": ["Times New Roman", "DejaVu Serif"],
        "svg.fonttype": "path",
        "svg.hashsalt": "truelook",
    }
)


def canvas(height):
    fig = plt.figure(figsize=(WIDTH / 25.4, height / 25.4))
    ax = fig.add_axes((0, 0, 1, 1))
    ax.set_xlim(0, WIDTH)
    ax.set_ylim(height, 0)
    ax.axis("off")
    return fig, ax


def save(fig, name):
    fig.savefig(OUT / f"{name}.png", dpi=300)
    fig.savefig(OUT / f"{name}.svg", metadata={"Date": None})
    plt.close(fig)


def text(ax, x, y, s, size=9.5, **kw):
    kw.setdefault("ha", "center")
    kw.setdefault("va", "center")
    kw.setdefault("linespacing", 1.15)
    ax.text(x, y, s, fontsize=size, zorder=5, **kw)


def label(ax, x, y, s, size=8.5, **kw):
    """Chữ trên đường nối: nền trắng để không bị nét vẽ cắt qua."""
    text(ax, x, y, s, size, bbox={"fc": "white", "ec": "none", "pad": 0.6}, **kw)


def box(ax, x, y, w, h, s="", fill="white", size=9.5, bold=False, dashed=False):
    ax.add_patch(
        FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle="round,pad=0,rounding_size=1.5",
            fc=fill,
            ec="black",
            lw=0.8,
            ls="--" if dashed else "-",
            zorder=2,
        )
    )
    if s:
        text(ax, x + w / 2, y + h / 2, s, size, weight="bold" if bold else "normal")


def arrow(ax, *points, dashed=False, both=False):
    """Đường gấp khúc qua các điểm, mũi tên ở điểm cuối (hoặc cả hai đầu)."""
    style = "<|-|>" if both else "-|>"
    for a, b in zip(points[:-2], points[1:-1], strict=True):
        ax.plot(
            (a[0], b[0]),
            (a[1], b[1]),
            color="black",
            lw=0.8,
            ls="--" if dashed else "-",
            zorder=3,
        )
    ax.annotate(
        "",
        xy=points[-1],
        xytext=points[-2],
        arrowprops={
            "arrowstyle": style,
            "lw": 0.8,
            "color": "black",
            "shrinkA": 0,
            "shrinkB": 0,
            "mutation_scale": 8,
            "linestyle": "--" if dashed else "-",
        },
        zorder=3,
    )


def actor(ax, x, y, name):
    ax.add_patch(Circle((x, y), 2.6, fc="white", ec="black", lw=0.9))
    for a, b in (
        ((x, y + 2.6), (x, y + 9)),
        ((x - 4, y + 5), (x + 4, y + 5)),
        ((x, y + 9), (x - 3.5, y + 14)),
        ((x, y + 9), (x + 3.5, y + 14)),
    ):
        ax.plot((a[0], b[0]), (a[1], b[1]), color="black", lw=0.9)
    text(ax, x, y + 18.5, name, 9.5, weight="bold")


def use_case(ax, x, y, s, fill="white"):
    ax.add_patch(Ellipse((x, y), 46, 15, fc=fill, ec="black", lw=0.8, zorder=2))
    text(ax, x, y, s, 9)


def hinh_use_case():
    fig, ax = canvas(132)
    ax.add_patch(Rectangle((27, 3), 108, 126, fc="none", ec="black", lw=0.8))
    text(ax, 81, 8, "Hệ thống thử đồ trực tuyến", 10, weight="bold")
    actor(ax, 11, 50, "Khách hàng")
    actor(ax, 150, 27, "Quản trị\nviên")
    actor(ax, 150, 84, "Dịch vụ\nFASHN")

    customer = [
        (21, "Kiểm tra sản phẩm\ncó thử được không"),
        (43, "Tải ảnh và gửi\nyêu cầu thử đồ"),
        (65, "Theo dõi trạng thái,\nxem kết quả"),
        (87, "Xem số lượt\ncòn lại"),
        (109, "Xoá ảnh của mình"),
    ]
    for y, s in customer:
        use_case(ax, 53, y, s)
        ax.plot((16, 30), (57, y), color="black", lw=0.7)
    for y, s in ((24, "Tải ảnh sản phẩm,\nchọn loại ảnh"), (46, "Bật hoặc tắt thử đồ\ncho sản phẩm")):
        use_case(ax, 108, y, s)
        ax.plot((145, 131), (34, y), color="black", lw=0.7)
    use_case(ax, 108, 91, "Sinh ảnh người\nmặc đồ", GREY)
    ax.plot((145, 131), (91, 91), color="black", lw=0.7)
    arrow(ax, (72, 49), (92, 84), dashed=True)
    label(ax, 82, 66.5, "«include»")
    save(fig, "hinh1_use_case")


def hinh_kien_truc():
    fig, ax = canvas(140)
    ax.add_patch(Rectangle((41, 3), 116, 104, fc="none", ec="black", lw=0.8, ls="--"))
    text(ax, 155, 8, "Máy chủ của dự án", 9, ha="right", style="italic")
    box(ax, 3, 13, 30, 18, "Trình duyệt\n(Next.js)", bold=True)
    box(ax, 62, 13, 40, 18, "API\n(FastAPI)", GREY, bold=True)
    box(ax, 46, 50, 30, 17, "CSDL MariaDB\nbảng vton_tasks", size=9)
    box(ax, 84, 50, 30, 17, "MinIO\nlưu ảnh", size=9)
    box(ax, 122, 50, 30, 17, "Redis\nhàng đợi ARQ", size=9)
    box(ax, 62, 84, 40, 18, "Worker thử đồ\n(ARQ)", GREY, bold=True)
    box(ax, 58, 120, 48, 17, "FASHN VTON v1.5\n(Hugging Face Space)", DARK, bold=True)

    arrow(ax, (33, 22), (62, 22), both=True)
    label(ax, 47.5, 17.5, "HTTP")
    arrow(ax, (68, 31), (58, 50))
    label(ax, 60, 40, "tạo tác vụ")
    arrow(ax, (88, 31), (97, 50))
    label(ax, 94, 39, "lưu ảnh người")
    arrow(ax, (102, 27), (135, 50))
    label(ax, 122, 36.5, "đưa vào hàng đợi")
    arrow(ax, (58, 67), (68, 84), both=True)
    label(ax, 56, 76, "cập nhật trạng thái")
    arrow(ax, (97, 67), (88, 84), both=True)
    label(ax, 97, 76, "đọc, ghi ảnh")
    arrow(ax, (135, 67), (102, 90))
    label(ax, 125, 80, "giao việc")
    arrow(ax, (82, 102), (82, 120), both=True)
    label(ax, 82, 113.5, "HTTPS: gửi 2 ảnh, nhận 1 ảnh")
    save(fig, "hinh2_kien_truc_he_thong")


def hinh_tuan_tu():
    fig, ax = canvas(172)
    names = ["Trình duyệt", "API", "MinIO", "CSDL", "Redis", "Worker", "FASHN"]
    xs = [12 + i * 22.7 for i in range(len(names))]
    for x, name in zip(xs, names, strict=True):
        box(ax, x - 10, 3, 20, 9, name, GREY, size=9, bold=True)
        ax.plot((x, x), (12, 169), color="#777777", lw=0.6, ls=(0, (4, 3)), zorder=1)
    web, api, store, db, queue, worker, model = xs

    def message(y, a, b, s, reply=False):
        arrow(ax, (a, y), (b, y), dashed=reply)
        label(ax, (a + b) / 2, y - 2.4, s, 8)

    message(22, web, api, "gửi ảnh, đồng ý")
    ax.plot((api, api + 7, api + 7), (27, 27, 31), color="black", lw=0.8, zorder=3)
    arrow(ax, (api + 7, 31), (api, 31))
    text(ax, api + 9, 29, "kiểm tra và xử lý ảnh", 8, ha="left")
    message(39, api, store, "lưu ảnh")
    message(47, api, db, "tạo tác vụ: queued")
    message(55, api, queue, "đưa vào hàng đợi")
    message(63, api, web, "202 + mã tác vụ", reply=True)
    message(73, queue, worker, "giao việc")
    message(81, worker, db, "processing")
    message(89, worker, store, "đọc ảnh người, ảnh đồ")
    message(98, worker, model, "2 ảnh, loại đồ")
    message(109, model, worker, "ảnh kết quả", reply=True)
    message(118, worker, store, "lưu kết quả")
    message(126, worker, db, "succeeded")

    ax.add_patch(Rectangle((2, 133), 48, 22, fc="none", ec="black", lw=0.6))
    text(ax, 52, 137, "lặp mỗi 2 giây cho tới khi xong", 8, ha="left", style="italic")
    message(141, web, api, "hỏi trạng thái")
    message(150, api, web, "trạng thái", reply=True)
    message(164, web, api, "tải ảnh kết quả")
    save(fig, "hinh3_bieu_do_tuan_tu")


def hinh_trang_thai():
    fig, ax = canvas(74)
    ax.add_patch(Circle((5, 34), 2, fc="black"))
    box(ax, 16, 27, 30, 14, "queued\n(chờ xử lý)")
    box(ax, 70, 27, 32, 14, "processing\n(đang xử lý)", GREY)
    box(ax, 124, 4, 32, 14, "succeeded\n(thành công)")
    box(ax, 124, 56, 32, 14, "failed\n(thất bại)", DARK)
    arrow(ax, (7, 34), (16, 34))
    arrow(ax, (46, 31), (70, 31))
    label(ax, 58, 26.5, "worker nhận")
    arrow(ax, (86, 27), (86, 13), (31, 13), (31, 27))
    label(ax, 58, 13, "lỗi tạm thời, còn lượt thử")
    arrow(ax, (95, 27), (95, 11), (124, 11))
    label(ax, 109.5, 11, "có ảnh")
    arrow(ax, (95, 41), (95, 60), (124, 60))
    label(ax, 108, 52, "lỗi vĩnh viễn\nhoặc hết lượt thử")
    arrow(ax, (31, 41), (31, 66), (124, 66))
    label(ax, 62, 66, "chờ quá thời hạn")
    save(fig, "hinh4_trang_thai_tac_vu")


def hinh_quy_trinh():
    fig, ax = canvas(150)
    box(ax, 22, 3, 40, 11, "Ảnh người", GREY, bold=True)
    box(ax, 100, 3, 40, 11, "Ảnh món đồ", GREY, bold=True)
    box(ax, 17, 22, 50, 11, "Thu nhỏ cho vừa 864×864")
    box(ax, 95, 22, 50, 11, "Thu nhỏ cho vừa 864×864")
    arrow(ax, (42, 14), (42, 22))
    arrow(ax, (120, 14), (120, 22))

    box(ax, 4, 44, 34, 15, "DWPose\ntìm khung xương")
    box(ax, 46, 44, 34, 15, "Human parser\nphân vùng ảnh")
    box(ax, 95, 44, 50, 15, "Ảnh người mẫu: tách món đồ\nẢnh trải phẳng: giữ nguyên", size=9)
    arrow(ax, (42, 33), (42, 38), (21, 38), (21, 44))
    arrow(ax, (42, 33), (42, 38), (63, 38), (63, 44))
    arrow(ax, (120, 33), (120, 44))

    box(ax, 4, 68, 34, 13, "Ảnh khung xương")
    box(ax, 46, 68, 34, 13, "Ảnh người đã che\nvùng đồ cũ", size=9)
    box(ax, 95, 68, 50, 13, "Ảnh món đồ và khung xương đồ", size=9)
    arrow(ax, (21, 59), (21, 68))
    arrow(ax, (63, 59), (63, 68))
    arrow(ax, (120, 59), (120, 68))

    box(ax, 30, 92, 100, 11, "Đệm về đúng 576×864 (rộng × cao)")
    arrow(ax, (21, 81), (21, 87), (45, 87), (45, 92))
    arrow(ax, (63, 81), (63, 92))
    arrow(ax, (120, 81), (120, 92))

    box(ax, 30, 111, 100, 15, "Mạng MMDiT khử nhiễu 20 bước\n(rectified flow, guidance 1,5)", DARK, bold=True)
    arrow(ax, (80, 103), (80, 111))
    box(ax, 137, 112, 21, 13, "Loại đồ", size=9)
    arrow(ax, (137, 118.5), (130, 118.5))

    box(ax, 45, 135, 70, 11, "Bỏ viền đệm: ảnh người mặc đồ mới", GREY, bold=True)
    arrow(ax, (80, 126), (80, 135))
    save(fig, "hinh5_quy_trinh_fashn")


def hinh_mang():
    fig, ax = canvas(160)
    box(ax, 6, 3, 66, 17, "Ảnh nhiễu (3) + ảnh người (3)\n+ khung xương (1) = 7 kênh", GREY, size=9)
    box(ax, 88, 3, 66, 17, "Ảnh món đồ (3)\n+ khung xương đồ (1) = 4 kênh", GREY, size=9)
    box(ax, 12, 29, 54, 12, "Chia ô 12×12: 3456 token", size=9)
    box(ax, 94, 29, 54, 12, "Chia ô 12×12: 3456 token", size=9)
    box(ax, 12, 50, 54, 14, "Patch mixer × 4\n(chỉ xử lý token người)", size=9)
    arrow(ax, (39, 20), (39, 29))
    arrow(ax, (121, 20), (121, 29))
    arrow(ax, (39, 41), (39, 50))

    box(ax, 12, 74, 118, 15, "Double-stream × 8\nhai luồng có trọng số riêng, dùng chung một phép attention", size=9.5)
    arrow(ax, (39, 64), (39, 74))
    arrow(ax, (121, 41), (121, 74))
    box(ax, 30, 97, 100, 13, "Single-stream × 16 (ghép thành 6912 token)")
    arrow(ax, (80, 89), (80, 97))
    box(ax, 30, 118, 100, 13, "Lớp cuối: bỏ token món đồ, ghép token thành ảnh", size=9)
    arrow(ax, (80, 110), (80, 118))
    box(ax, 30, 141, 100, 15, "Đầu ra: vận tốc v (3 kênh)\nbước Euler: x ← x + dt · v", DARK)
    arrow(ax, (80, 131), (80, 141))

    box(ax, 136, 74, 21, 57, "Điều\nkiện:\nbước t\nvà loại\nđồ", size=9)
    arrow(ax, (136, 81.5), (130, 81.5))
    arrow(ax, (136, 103.5), (130, 103.5))
    arrow(ax, (136, 124.5), (130, 124.5))
    arrow(ax, (30, 148.5), (2.5, 148.5), (2.5, 11.5), (6, 11.5), dashed=True)
    label(ax, 2.8, 108, "lặp 20 bước", 9, rotation=90)
    save(fig, "hinh6_kien_truc_mang")


def hinh_vung_che():
    fig, ax = canvas(104)
    columns = [("Vùng trên ảnh người", 3, 64), ("tops", 67, 30), ("bottoms", 97, 30), ("one-pieces", 127, 30)]
    rows = [
        ("Áo, đầm, khăn choàng", "Che", "–", "Che"),
        ("Quần, chân váy, thắt lưng", "–", "Che", "Che"),
        ("Cánh tay", "Che", "Giữ", "Che"),
        ("Thân người", "Che", "–", "Che"),
        ("Chân", "Giữ", "Che", "Che"),
        ("Bàn tay", "Giữ", "–", "Giữ"),
        ("Bàn chân", "–", "Giữ", "Giữ"),
        ("Mặt, tóc, kính, mũ, túi, trang sức", "Giữ", "Giữ", "Giữ"),
    ]
    top, height = 3, 9.5

    def cell(x, y, w, s, fill="white", bold=False):
        ax.add_patch(Rectangle((x, y), w, height, fc=fill, ec="black", lw=0.7))
        text(ax, x + w / 2, y + height / 2, s, 9.5, weight="bold" if bold else "normal")

    for name, x, w in columns:
        cell(x, top, w, name, DARK, True)
    for i, (region, *values) in enumerate(rows, start=1):
        y = top + i * height
        cell(3, y, 64, region)
        for value, (_, x, w) in zip(values, columns[1:], strict=True):
            cell(x, y, w, value, GREY if value == "Che" else "white")
    text(ax, 3, 93, "Che: tô xám để mô hình vẽ lại.  Giữ: được bảo vệ khỏi vùng che.", 9, ha="left")
    text(ax, 3, 98.5, "–: không phải mục tiêu, nhưng có thể bị chạm khi vùng che được nới rộng.", 9, ha="left")
    save(fig, "hinh7_vung_che_theo_loai_do")


def hinh_kha_nang():
    fig, ax = canvas(98)
    box(ax, 57, 3, 46, 11, "FASHN VTON v1.5", DARK, bold=True)
    groups = [
        (3, "Làm được", ["Thay áo, quần, váy, đầm", "Đồ trải phẳng hoặc mẫu mặc", "Vẽ đồ theo dáng, tư thế", "Giữ mặt, tóc, kính, túi", "1–4 phương án khi tự chạy"]),
        (56, "Được, còn hạn chế", ["Giữ đúng dáng người", "Đổi đồ dài sang ngắn", "Mặc nhiều lớp", "Sari, trang phục vạt dài", "Độ nét tối đa 576×864"]),
        (109, "Không làm được", ["Thử giày, mũ, túi", "Đổi màu, thêm logo", "Chọn size, độ rộng", "Chọn sơ vin hay thả ngoài", "Video, phóng nét ảnh"]),
    ]
    arrow(ax, (80, 14), (80, 19), (27, 19), (27, 24))
    arrow(ax, (80, 14), (80, 24))
    arrow(ax, (80, 14), (80, 19), (133, 19), (133, 24))
    for x, title, items in groups:
        box(ax, x, 24, 48, 11, title, GREY, bold=True)
        for i, item in enumerate(items):
            box(ax, x, 38 + i * 11.5, 48, 9.5, item, size=9)
    save(fig, "hinh8_kha_nang_mo_hinh")


if __name__ == "__main__":
    for draw in (
        hinh_use_case,
        hinh_kien_truc,
        hinh_tuan_tu,
        hinh_trang_thai,
        hinh_quy_trinh,
        hinh_mang,
        hinh_vung_che,
        hinh_kha_nang,
    ):
        draw()
    print(f"Đã vẽ 8 sơ đồ vào {OUT}")
