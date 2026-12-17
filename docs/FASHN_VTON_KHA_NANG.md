# FASHN VTON v1.5 làm được những gì

Nghiên cứu ngày 2026-12-14. Cách mô hình hoạt động bên trong: [FASHN_VTON_1_5.md](FASHN_VTON_1_5.md). Cách dự án gọi nó: [VTON_2D.md](VTON_2D.md).

**Độ tin cậy của từng ý** được ghi bằng nhãn:

| Nhãn | Nghĩa |
|---|---|
| **Mã** | Đọc trực tiếp trong mã nguồn |
| **Tác giả** | FASHN công bố, dự án chưa kiểm chứng |
| **Đã thử** | Dự án đã chạy thật |
| **Người dùng** | Người khác báo cáo trên GitHub hoặc Hugging Face |
| **Suy ra** | Mình suy luận từ mã, chưa chạy thử |

Mã được đọc qua công cụ tải trang web, chưa clone về máy.

## 1. Sơ đồ tổng quan

Bộ sơ đồ đầy đủ cho báo cáo: [SO_DO_BAO_CAO.md](SO_DO_BAO_CAO.md).

![Khả năng và giới hạn của mô hình](hinh/hinh8_kha_nang_mo_hinh.png)

## 2. Đầu vào, tùy chọn, đầu ra

![Quy trình xử lý ảnh của mô hình](hinh/hinh5_quy_trinh_fashn.png)

| Tùy chọn (**Mã**) | Giá trị | Mặc định của thư viện | Dự án đang dùng |
|---|---|---|---|
| `category` | `tops`, `bottoms`, `one-pieces` | bắt buộc | theo danh mục sản phẩm |
| `garment_photo_type` | `flat-lay`, `model` | `model` | `flat-lay`; `model` với ảnh loại `on_model` |
| `segmentation_free` | `true`, `false` | `true` | `false` |
| `num_timesteps` | 20 nhanh, 30 cân bằng, 50 đẹp | 30 | 20 |
| `guidance_scale` | số thực | 1,5 | 1,5 |
| `seed` | số nguyên; đổi seed ra kết quả khác | 42 | 42 |
| `num_samples` | 1 đến 4 | 1 | không dùng được: Space không nhận tham số này |

## 3. Loại đồ và vùng bị thay

Đây là chế độ dự án đang dùng (`segmentation_free=false`): vùng cần thay bị tô xám trước khi đưa vào mô hình (**Mã**: `preprocessing/agnostic.py`, nhãn lấy từ gói `fashn_human_parser`).

![Vùng ảnh bị che theo từng loại đồ](hinh/hinh7_vung_che_theo_loai_do.png)

Cả ba loại đều giữ mặt, tóc, trang sức, túi, kính, mũ.

Ba điều cần hiểu đúng:

- **"Giữ" không phải chép nguyên điểm ảnh.** Mô hình vẽ lại cả bức ảnh, các vùng giữ chỉ là thứ nó được nhìn thấy (**Mã**).
- **Vùng xóa được nới rộng** ra xung quanh, nên nền sát người cũng được vẽ lại (**Mã**).
- **Người đang mặc đầm mà thử `tops`** thì cả đầm bị xóa, mô hình phải tự nghĩ ra phần dưới (**Suy ra**).

## 4. Hai chế độ: che áo cũ hay không

| | `segmentation_free=true` (không che) | `false` (che, dự án đang dùng) |
|---|---|---|
| Dáng của đồ mới | Theo đúng kiểu đồ, không bị bó theo đồ cũ (**Tác giả**) | Có thể bị ảnh hưởng bởi vùng che (**Suy ra**) |
| Giữ dáng người | Tốt hơn, chưa hoàn hảo (**Tác giả**) | Kém hơn (**Tác giả**) |
| Dấu vết đồ cũ | Có thể còn khi đổi dài sang ngắn (**Tác giả**) | Đồ cũ đã bị che |
| Ảnh thử của dự án | Vạt áo lấn vào quần, 29,8 giây | Sơ vin gọn, 45,0 giây (**Đã thử**, một cặp ảnh) |

Chế độ mặc định của tác giả là không che. Dự án chọn che chỉ dựa trên một cặp ảnh, nên đây là điểm đáng thử thêm.

## 5. Chi tiết từng khả năng

### 5.1. Loại trang phục

| Loại | Ví dụ | Tình trạng |
|---|---|---|
| `tops` | áo thun, sơ mi, hoodie, blazer | **Đã thử** với sơ mi |
| `bottoms` | quần, chân váy; đổi quần thành váy | **Tác giả** có ví dụ, dự án chưa thử |
| `one-pieces` | đầm, váy cưới, đầm đuôi cá | **Tác giả** có ví dụ, dự án chưa thử |
| Sari, khăn quàng dài | | Khó, dễ thủng lộ nền (**Người dùng** báo, **Tác giả** xác nhận) |
| Kurta (áo tunic Ấn Độ) | | Ổn hơn sari (**Tác giả**) |
| Áo dài | | Chưa có thông tin, chưa thử |
| Giày, mũ, túi, kính | | Không hỗ trợ. Trả lời trên [GitHub #5](https://github.com/fashn-AI/fashn-vton-1.5/issues/5) nói mô hình chỉ cho quần áo (không rõ người trả lời có phải tác giả) |

### 5.2. Người trong ảnh

- Tư thế được đọc gồm thân, bàn tay và khuôn mặt; không đọc bàn chân (**Mã**).
- Ảnh nhiều người: chỉ lấy tư thế của một người, người nổi bật nhất (**Mã**).
- Ảnh không có người: nhiều khả năng không báo lỗi mà vẫn sinh ảnh vô nghĩa (**Suy ra**). Dự án cũng chưa kiểm tra việc này.
- Có ví dụ giữ được hijab, hình xăm, tóc che vai (**Tác giả**).
- Dáng người đôi khi lệch so với ảnh gốc (**Tác giả** thừa nhận, **Người dùng** phàn nàn).
- Nam mặc đồ nữ hoặc ngược lại: mô hình vẽ theo dáng người mặc. Sơ mi nam lên người nữ được bó eo, thu vai (**Đã thử**).

### 5.3. Ảnh món đồ

- `flat-lay`: ảnh sản phẩm trải phẳng, dùng nguyên ảnh (**Mã**).
- `model`: ảnh người khác đang mặc món đó, mô hình tự tách lấy đồ và bỏ phần còn lại (**Mã**).

**Trong dự án:** admin chọn loại ảnh "Worn by a model" (`on_model`) cho ảnh có người đang mặc; chỉ loại này được gửi là `model`. Nhãn cũ `model_photo` vẫn gửi `flat-lay`, vì đó là nhãn mặc định của khung tải ảnh và cả 19 ảnh mang nhãn này trong database phát triển đều là ảnh áo không người. Ảnh `on_model` chưa được thử thật với mô hình.

### 5.4. Nhiều lớp và phối đồ

- Có một ví dụ khoác ngoài giữ nguyên, áo trong được thay (**Tác giả**). Không có tùy chọn điều khiển việc này.
- Mỗi lần gọi chỉ một món. Muốn phối cả áo và quần thì gọi hai lần, lấy ảnh kết quả lần một làm ảnh người lần hai (**Suy ra**, chưa thử; chất lượng có thể giảm và tốn gấp đôi lượt).

## 6. Không làm được

| Việc | Lý do |
|---|---|
| Thiết kế áo, đổi màu, thêm logo theo lệnh | Không có đầu vào chữ (**Mã**) |
| Gợi ý size, mô phỏng rộng hay chật | Không nhận số đo hay size (**Mã**) |
| Chọn sơ vin hay thả ngoài | Không có tùy chọn (**Mã**) |
| Video | Chỉ có ở API trả phí của FASHN (**Tác giả**) |
| Ảnh lớn hơn 576×864 | Giới hạn của mạng (**Mã**, **Tác giả**) |
| Huấn luyện thêm cho đồ riêng | Không công bố mã huấn luyện |

Cách đi vòng cho việc đổi màu, thêm logo: sửa ảnh món đồ trước (bằng khung vẽ 2D) rồi mới gửi cho mô hình (**Suy ra**, chưa làm).

## 7. Thành phần dùng riêng được

Mã nguồn kèm hai công cụ có thể dùng độc lập với việc thử đồ:

| Công cụ | Làm gì | Ví dụ dùng |
|---|---|---|
| [FASHN Human Parser](https://github.com/fashn-AI/fashn-human-parser) | Gán 18 nhãn cho từng điểm ảnh: mặt, tóc, áo, đầm, váy, quần, thắt lưng, túi, mũ, khăn, kính, tay, bàn tay, chân, bàn chân, thân, trang sức, nền | Tách món đồ khỏi ảnh người mẫu |
| DWPose | Tìm khớp người, tay, mặt | Kiểm tra ảnh khách có người hay không trước khi trừ lượt |

## 8. Yêu cầu để tự chạy

- Cần Python 3.10 trở lên, trọng số khoảng 2 GB cùng DWPose, bộ phân vùng khoảng 244 MB, GPU khoảng 8 GB VRAM.
- CPU chạy được nhưng phải đổi `onnxruntime-gpu` sang `onnxruntime` (**Tác giả**), và rất chậm (**Suy ra**).
- Card từ RTX 30 trở lên chạy ở bf16; card cũ hơn dùng fp32, tốn bộ nhớ hơn (**Mã**, **Tác giả**).
- Con số 5 giây và 8 GB là **Tác giả** công bố. **Đã thử** trên Space miễn phí: 30,6 giây với 30 bước.

## 9. Giấy phép

| Thành phần | Giấy phép |
|---|---|
| FASHN VTON v1.5 (mã, trọng số) | Apache-2.0 |
| DWPose, YOLOX | Apache-2.0 |
| Human Parser (bắt buộc khi chạy) | [NVIDIA SegFormer](https://github.com/NVlabs/SegFormer/blob/master/LICENSE): chỉ nghiên cứu, đánh giá |

Dòng cuối là rủi ro nếu bán hàng thật: cần kiểm tra pháp lý trước khi dùng thương mại.

## 10. Việc dự án có thể làm tiếp

Đây là đề xuất, chưa làm cái nào.

| Việc | Lợi ích | Công sức |
|---|---|---|
| Từ chối ảnh không có người trước khi trừ lượt | Không phí hạn mức ít ỏi | Vừa |
| So `segmentation_free` trên nhiều ảnh | Chọn chế độ đúng | Nhỏ, tốn hạn mức |
| Thử `bottoms` và `one-pieces` | Biết hai loại này có đủ tốt để mở cho khách | Nhỏ, tốn hạn mức |
| Phối áo và quần qua hai lần gọi | Tính năng "thử cả bộ" | Vừa |

## 11. Nguồn

- [Mã nguồn](https://github.com/fashn-AI/fashn-vton-1.5), [model card](https://huggingface.co/fashn-ai/fashn-vton-1.5)
- [Trang nghiên cứu của FASHN](https://fashn.ai/research/vton-1-5), [bài công bố](https://fashn.ai/blog/fashn-vton-1-5-open-source-release)
- [Issue trên GitHub](https://github.com/fashn-AI/fashn-vton-1.5/issues?q=is%3Aissue), [thảo luận trên Hugging Face](https://huggingface.co/fashn-ai/fashn-vton-1.5/discussions)

Cộng đồng còn ít phản hồi (3 issue, 1 thảo luận tại thời điểm đọc), nên nhiều ý mới chỉ dựa vào tác giả.
