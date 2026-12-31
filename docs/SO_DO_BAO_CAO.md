# Sơ đồ cho báo cáo đồ án: thử đồ trên ảnh

Mỗi hình có bản PNG (300 dpi, dùng cho Word) và SVG (phóng to không vỡ) trong thư mục [hinh](hinh). Hình rộng 16 cm, chèn ở cỡ 100% là vừa khổ A4. Đổi số hình theo số chương của báo cáo.

Sửa nội dung hình trong [ve_so_do.py](hinh/ve_so_do.py) rồi chạy lại:

```powershell
python docs/hinh/ve_so_do.py
```

Nguồn số liệu của các hình: mã nguồn dự án (hình 1 đến 4) và mã nguồn FASHN VTON v1.5 (hình 5 đến 8), xem [FASHN_VTON_KHA_NANG.md](FASHN_VTON_KHA_NANG.md). Hình 8 gồm cả điều tác giả công bố mà dự án chưa kiểm chứng.

## Hình 1. Biểu đồ use case chức năng thử đồ

![Hình 1. Biểu đồ use case chức năng thử đồ](hinh/hinh1_use_case.png)

Khách hàng kiểm tra sản phẩm, gửi ảnh, theo dõi kết quả và xoá ảnh của mình. Quản trị viên chuẩn bị ảnh sản phẩm và bật tắt tính năng theo từng sản phẩm. Việc sinh ảnh do dịch vụ FASHN thực hiện.

File: [PNG](hinh/hinh1_use_case.png), [SVG](hinh/hinh1_use_case.svg)

## Hình 2. Kiến trúc hệ thống thử đồ trên ảnh

![Hình 2. Kiến trúc hệ thống thử đồ trên ảnh](hinh/hinh2_kien_truc_he_thong.png)

API chỉ nhận yêu cầu rồi trả lời ngay; việc sinh ảnh nặng được chuyển cho worker qua hàng đợi Redis. Ảnh nằm trong MinIO, trạng thái nằm trong MariaDB. Mô hình chạy ở dịch vụ ngoài. Worker còn lại của dự án, `arq_worker` (email, đơn hàng), không có trong hình vì không tham gia thử đồ.

File: [PNG](hinh/hinh2_kien_truc_he_thong.png), [SVG](hinh/hinh2_kien_truc_he_thong.svg)

## Hình 3. Biểu đồ tuần tự một lần thử đồ

![Hình 3. Biểu đồ tuần tự một lần thử đồ](hinh/hinh3_bieu_do_tuan_tu.png)

Xử lý bất đồng bộ: khách nhận mã tác vụ ngay, sau đó trình duyệt hỏi trạng thái mỗi 2 giây cho tới khi có ảnh.

File: [PNG](hinh/hinh3_bieu_do_tuan_tu.png), [SVG](hinh/hinh3_bieu_do_tuan_tu.svg)

## Hình 4. Biểu đồ trạng thái của một tác vụ thử đồ

![Hình 4. Biểu đồ trạng thái của một tác vụ thử đồ](hinh/hinh4_trang_thai_tac_vu.png)

Lỗi tạm thời, kể cả worker bị dừng giữa lúc vẽ, đưa tác vụ về hàng đợi để thử lại; lỗi vĩnh viễn hoặc hết lượt thì chuyển sang thất bại.

File: [PNG](hinh/hinh4_trang_thai_tac_vu.png), [SVG](hinh/hinh4_trang_thai_tac_vu.svg)

## Hình 5. Quy trình xử lý ảnh của FASHN VTON v1.5 (chế độ che đồ cũ)

![Hình 5. Quy trình xử lý ảnh của FASHN VTON v1.5 (chế độ che đồ cũ)](hinh/hinh5_quy_trinh_fashn.png)

Ảnh người được tách khung xương và phân vùng, vùng đồ cũ bị che. Mạng nhận ảnh người đã che cùng ảnh món đồ rồi vẽ ra ảnh mới qua nhiều bước khử nhiễu.

File: [PNG](hinh/hinh5_quy_trinh_fashn.png), [SVG](hinh/hinh5_quy_trinh_fashn.svg)

## Hình 6. Kiến trúc mạng MMDiT của FASHN VTON v1.5

![Hình 6. Kiến trúc mạng MMDiT của FASHN VTON v1.5](hinh/hinh6_kien_truc_mang.png)

Mạng làm việc trực tiếp trên điểm ảnh, không dùng VAE. Luồng người và luồng đồ được xử lý riêng rồi trao đổi thông tin qua attention chung. Đầu ra mỗi bước là vận tốc dùng cho phương pháp Euler.

File: [PNG](hinh/hinh6_kien_truc_mang.png), [SVG](hinh/hinh6_kien_truc_mang.svg)

## Hình 7. Vùng ảnh bị che theo từng loại đồ

![Hình 7. Vùng ảnh bị che theo từng loại đồ](hinh/hinh7_vung_che_theo_loai_do.png)

Loại đồ quyết định vùng nào được vẽ lại và vùng nào được bảo vệ.

File: [PNG](hinh/hinh7_vung_che_theo_loai_do.png), [SVG](hinh/hinh7_vung_che_theo_loai_do.svg)

## Hình 8. Khả năng và giới hạn của FASHN VTON v1.5

![Hình 8. Khả năng và giới hạn của FASHN VTON v1.5](hinh/hinh8_kha_nang_mo_hinh.png)

Mô hình chuyên thay quần áo; không thiết kế trang phục, không gợi ý size và không xử lý phụ kiện.

File: [PNG](hinh/hinh8_kha_nang_mo_hinh.png), [SVG](hinh/hinh8_kha_nang_mo_hinh.svg)
