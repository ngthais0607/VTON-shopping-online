# FASHN VTON v1.5: cách nó thay áo, và chuyện tự thiết kế áo

Nghiên cứu ngày 2026-12-14 từ mã nguồn [fashn-AI/fashn-vton-1.5](https://github.com/fashn-AI/fashn-vton-1.5) (nhánh `main`, giấy phép Apache-2.0).

Mã được đọc qua công cụ tải trang web, chưa clone về máy; chi tiết từng dòng nên đối chiếu lại khi cần. Danh sách đầy đủ những gì mô hình làm được: [FASHN_VTON_KHA_NANG.md](FASHN_VTON_KHA_NANG.md).

## 1. Ý tưởng chính

Mô hình **không cắt áo rồi dán lên người**. Nó **vẽ lại cả bức ảnh** từ nhiễu ngẫu nhiên, trong lúc nhìn hai thứ: ảnh người (giữ mặt, dáng, nền) và ảnh áo (lấy kiểu, màu, họa tiết).

```
Ảnh người ──► khung xương (DWPose) ─┐
                                    ├─► [ Transformer MMDiT ] ──► ảnh người mặc áo mới
Ảnh áo ─────► lọc lấy phần áo ──────┘        ▲
                                             │ bắt đầu từ nhiễu, lặp 30 bước
Loại đồ: tops / bottoms / one-pieces ────────┘
```

## 2. Từng bước

Đường dẫn tính từ `src/fashn_vton/`.

| # | Bước | Việc xảy ra | Trong code |
|---|---|---|---|
| 1 | Thu nhỏ | Ảnh người và ảnh áo được thu cho vừa 864×864 (không phóng to) | `pipeline.py` `TryOnPipeline.__call__` |
| 2 | Lấy khung xương | DWPose tìm khớp vai, khuỷu, hông... vẽ thành ảnh đen trắng. Ảnh áo kiểu `flat-lay` dùng khung xương giả | `pipeline.py` |
| 3 | Phân vùng | Human parser gán nhãn từng điểm ảnh: áo, quần, tay, mặt, tóc | gói `fashn_human_parser` |
| 4 | Chuẩn bị ảnh người | Mặc định (`segmentation_free=True`) **giữ nguyên ảnh**. Nếu tắt: tô xám vùng áo cũ và tay, chừa mặt và bàn tay | `preprocessing/agnostic.py` `create_clothing_agnostic_image` |
| 5 | Chuẩn bị ảnh áo | Ảnh có người mẫu: tô xám mọi thứ không phải áo. Ảnh `flat-lay`: giữ nguyên | `create_garment_image` |
| 6 | Đệm khung | Đưa về đúng 576×864 (rộng × cao), phần thừa đệm đen | `preprocessing/transforms.py` `ResizePad` |
| 7 | Chia ô | Ảnh được cắt thành ô 12×12, mỗi ảnh thành 72×48 = 3456 "token" | `tryon_mmdit.py` |
| 8 | Sinh ảnh | Khử nhiễu 30 bước (mục 3) | `pipeline.py` `_sample` |
| 9 | Trả kết quả | Bỏ viền đệm, xuất ảnh. **Không dán đè lên ảnh gốc** | `pipeline.py` |

## 3. Bên trong mạng

**Đầu vào ghép theo kênh:**

- Luồng người: ảnh nhiễu (3) + ảnh người (3) + khung xương (1) = 7 kênh.
- Luồng áo: ảnh áo (3) + khung xương áo (1) = 4 kênh.

**Các khối** (`tryon_mmdit.py`, `TryOnModel.forward`):

| Khối | Số lượng | Làm gì |
|---|---|---|
| Patch mixer | 4 | Chỉ xử lý token người, để hiểu dáng người trước |
| Double-stream | 8 | Người và áo có trọng số riêng nhưng **chung một phép attention**. Đây là chỗ mô hình học "điểm này trên người lấy vải ở điểm nào trên áo" |
| Single-stream | 16 | Gộp hai luồng thành một chuỗi 6912 token, xử lý chung |
| Lớp cuối | 1 | Bỏ token áo, biến token người lại thành ảnh |

Loại đồ (`tops` = 1, `bottoms` = 2, `one-pieces` = 3) được cộng vào embedding của bước thời gian. Không có VAE, không có bộ mã hóa văn bản.

**Vòng lặp sinh ảnh** (rectified flow):

1. Bắt đầu từ ảnh nhiễu hoàn toàn.
2. Mỗi bước, mạng đoán hướng cần đi ("vận tốc") hai lần: có điều kiện (`v_c`) và không điều kiện (`v_u`).
3. Kết hợp theo classifier-free guidance: `v = v_u + 1.5 × (v_c − v_u)`. Bước cuối chỉ dùng `v_c`.
4. Đi một bước Euler: `ảnh = ảnh + dt × v`.
5. Lặp đủ 30 bước. Lịch thời gian lệch (`mu = 1.5`) để dành nhiều bước hơn cho giai đoạn còn nhiễu nhiều.

### Vì sao kết quả đôi khi lệch

Vì mô hình vẽ lại toàn bộ ảnh và mặc định không khóa vùng nào, những chỗ ngoài áo cũng có thể thay đổi, và ảnh ra nhỏ hơn ảnh gốc. Lần thử của dự án bị lỗi ở cổ chữ V có thể do nguyên nhân này (suy đoán, chưa kiểm chứng).

## 4. Có tự thiết kế áo được không

| Nơi | Tự thiết kế? |
|---|---|
| **FASHN VTON v1.5 (bản mở)** | **Không.** Không có ô nhập mô tả, không đổi màu, không chèn logo. Chỉ nhận ảnh áo có sẵn |
| FASHN API [`edit`](https://docs.fashn.ai/api-reference/edit) (Experimental, trả phí) | Nhận câu lệnh, mặt nạ và ảnh mẫu vải. Tài liệu chỉ nêu ví dụ thêm phụ kiện; đổi màu hay in logo **không được ghi** |
| FASHN [Agent Images](https://docs.fashn.ai/api-reference/agent-images) (Experimental, trả phí) | Làm theo câu lệnh tự do; tài liệu không nhắc việc thiết kế áo |
| **Dự án TrueLook** | **Chưa có.** Không có trình thiết kế áo trong backend hay frontend |

### Nếu muốn thêm (đề xuất, chưa làm, chưa thử)

1. Frontend: khung vẽ 2D cho khách đặt logo hoặc chữ lên ảnh áo trơn (`flat-lay`), chọn màu nền áo.
2. Ghép thành một ảnh PNG.
3. Gửi ảnh đó làm ảnh áo cho try-on như bình thường. Họa tiết đi theo ảnh nên không cần sửa mô hình.

Rủi ro: chữ nhỏ và chi tiết mảnh dễ bị mờ ở độ phân giải 576×864. API hiện lấy ảnh áo từ sản phẩm trong database, nên cần thêm đường nhận ảnh thiết kế của khách, kèm kiểm duyệt nội dung.

## 5. Dự án đang gọi mô hình thế nào

`FashnVtonEngine` trong `backend/app/integrations/vton_engine.py` gửi: ảnh người, ảnh áo, loại đồ, loại ảnh đồ (`flat-lay`, hoặc `model` với ảnh `on_model`), 20 bước, guidance 1,5, seed 42, `segmentation_free=false`. Chi tiết: [VTON_2D.md](VTON_2D.md), mục 6.

Thử ảnh người nữ với sơ mi nam: mô hình tự vẽ áo ôm theo dáng nữ. Đây là hành vi sẵn có của mô hình, không phải tính năng thiết kế; không chỉnh được độ rộng hay kiểu cắt. Xem [VTON_2D.md](VTON_2D.md), mục 10.
