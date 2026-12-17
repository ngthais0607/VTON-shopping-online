# VTON 2D: thử đồ trên ảnh bằng FASHN VTON v1.5

Khách tải ảnh chân dung của mình, hệ thống vẽ lại ảnh đó với món đồ đang xem. Việc sinh ảnh chạy bất đồng bộ qua hàng đợi.

Hệ thống chỉ dùng **một mô hình**: [FASHN VTON v1.5](https://github.com/fashn-AI/fashn-vton-1.5) (mã nguồn mở, Apache-2.0). Cách mô hình thay áo: [FASHN_VTON_1_5.md](FASHN_VTON_1_5.md). Mô hình làm được gì: [FASHN_VTON_KHA_NANG.md](FASHN_VTON_KHA_NANG.md). Thử áo trên ma-nơ-canh: [VTON_3D.md](VTON_3D.md).

## 1. Mô hình chạy ở đâu

Backend không chạy mô hình. Nó gọi một app Gradio qua HTTP:

| `VTON_FASHN_URL` | Ý nghĩa |
|---|---|
| Mặc định: `https://fashn-ai-fashn-vton-1-5.hf.space` | Space công khai của FASHN trên Hugging Face |
| Địa chỉ máy của bạn | Máy có GPU (khoảng 8 GB VRAM) chạy cùng app đó |

**Ảnh của khách được gửi tới máy đó.** Với Space công khai, đó là máy chủ của Hugging Face.

Space công khai giới hạn thời gian GPU mỗi ngày ([ZeroGPU](https://huggingface.co/docs/hub/spaces-zerogpu)): 2 phút khi không đăng nhập, 5 phút với tài khoản miễn phí, 40 phút với PRO. Tức là chỉ vài ảnh một ngày cho **cả hệ thống** nếu không trả phí. Đặt `VTON_HF_TOKEN` để dùng hạn mức của tài khoản mình.

## 2. Luồng hoạt động

```
Trang sản phẩm ── GET eligibility ──► hiện nút thử đồ
      │
      ▼
TryOnModal: chọn ảnh + đồng ý
      │  POST /api/v1/vton/tasks   (multipart + Idempotency-Key)
      ▼
FastAPI: kiểm tra → xử lý ảnh → lưu MinIO → ghi VtonTask(queued) → enqueue → trả 202
      ▼
Redis (hàng đợi ARQ "vton")
      ▼
Worker: queued → processing → tải ảnh người + ảnh áo
      ▼
CachedVtonEngine ── có trong cache? ──► trả luôn
      │ không
      ▼
FashnVtonEngine ──► app FASHN v1.5
      ▼
kiểm tra ảnh trả về → lưu MinIO → succeeded | failed
      ▲
TryOnModal hỏi GET /tasks/{id} mỗi 2 giây → tải /tasks/{id}/result
```

## 3. Mã nguồn

Đường đi của code, chỗ gọi API và giải thích từng hàm: [VTON_2D_LUONG_CODE.md](VTON_2D_LUONG_CODE.md).

| Đường dẫn (trong `backend/app/`) | Nội dung |
|---|---|
| `integrations/vton_engine.py` | `FashnVtonEngine` (lời gọi mô hình) và cache |
| `features/vton/router.py`, `schemas.py` | API cho khách |
| `features/vton/service.py` | Điều kiện, hạn mức, tạo và xóa tác vụ |
| `features/vton/mapping.py` | Danh mục → loại đồ, chọn ảnh áo |
| `features/vton/model.py` | Bảng `vton_tasks` |
| `jobs/vton.py` | Xử lý tác vụ, thử lại, khôi phục, dọn ảnh |
| `vton_worker.py` | Worker ARQ và cron |

Ngoài ra: `backend/scripts/prewarm_vton.py`, `frontend/components/store/try-on-modal.tsx`, `frontend/lib/vton.ts`.

## 4. Lời gọi mô hình

`FashnVtonEngine.run(person, garment, cloth_type)` làm lần lượt:

1. Đổi hai ảnh thành PNG RGB, xoay theo EXIF, nền trong suốt thành trắng, thu cạnh dài về tối đa 864 px (cỡ mô hình đọc).
2. `POST /gradio_api/upload` hai ảnh.
3. `POST /gradio_api/call/try_on`.
4. Đọc luồng sự kiện `GET /gradio_api/call/try_on/{event_id}` tới `complete` hoặc `error`.
5. Tải ảnh kết quả, đổi thành PNG. Chỉ tải từ đúng máy đã cấu hình (chống SSRF).

Tham số gửi đi:

| Tham số | Giá trị | Ghi chú |
|---|---|---|
| `category` | `upper` → `tops`, `lower` → `bottoms`, `overall` → `one-pieces` | |
| `garment_photo_type` | `flat-lay`; `model` nếu ảnh có loại `on_model` | Admin chọn "Worn by a model" khi tải ảnh có người đang mặc món đó |
| `num_timesteps` | 20 | Mức "nhanh" của FASHN |
| `guidance_scale` | 1,5 | |
| `seed` | 42 | |
| `segmentation_free` | `false` | Che áo cũ trước khi vẽ (xem mục 8) |

Lỗi: mạng, HTTP, app báo lỗi (kể cả hết hạn mức GPU) → `engine_error`, được thử lại. Quá `VTON_SERVICE_TIMEOUT_SECONDS` → `engine_timeout`. Ảnh hỏng hoặc loại đồ lạ → `invalid_input`, không thử lại.

## 5. API khách (`/api/v1/vton`)

| Method | Đường dẫn | Việc làm |
|---|---|---|
| GET | `/products/{id}/eligibility` | Sản phẩm có thử được không |
| GET | `/quota` | Số lượt còn lại trong 24 giờ |
| POST | `/tasks` | Tạo tác vụ, trả 202 |
| GET | `/tasks`, `/tasks/{id}` | Lịch sử, trạng thái |
| GET | `/tasks/{id}/person`, `/result` | Tải ảnh (chỉ chủ sở hữu) |
| DELETE | `/tasks/{id}` | Xóa ảnh người và kết quả |

## 6. Tạo tác vụ và hàng đợi

**Sản phẩm thử được khi:** tính năng bật, admin không tắt riêng sản phẩm, danh mục ánh xạ được sang loại đồ, loại đồ nằm trong `VTON_CLOTH_TYPES`, và có ảnh áo PNG/JPG/WebP (ưu tiên `vton_garment` > `flat_lay` > `catalog`).

**Kiểm tra khi tạo:** đồng ý xử lý ảnh, idempotency key, biến thể hợp lệ, mỗi người một tác vụ đang chạy, hạn mức 10 lượt / 24 giờ. Ảnh người ≤ 5 MB, cạnh ngắn ≥ 256 px, dọc hoặc vuông; được mã hóa lại JPEG nên **mất EXIF và GPS**.

**Worker:** nhận tác vụ bằng một câu `UPDATE ... WHERE status='queued'`; chỉ ghi kết quả khi tác vụ còn `processing`; thử lại tối đa 2 lần; một ảnh mỗi lúc. Cron cứu tác vụ treo (mỗi 30 giây) và xóa ảnh quá 24 giờ (mỗi giờ).

**Cache:** `CachedVtonEngine` tra theo SHA-256 của (ảnh người, ảnh áo, loại đồ, `fashn-v1.5`). Chỉ `scripts/prewarm_vton.py` được ghi, nên ảnh khách không bị cache. Hữu ích khi hạn mức GPU ít: dựng sẵn kết quả cho demo.

## 7. Cấu hình và cách chạy

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `VTON_ENABLED` | `true` | Bật tính năng |
| `VTON_FASHN_URL` | Space của FASHN | App chạy mô hình |
| `VTON_HF_TOKEN` | trống | Token Hugging Face (tùy chọn, không đưa vào git) |
| `VTON_CLOTH_TYPES` | `upper,lower,overall` | Loại đồ mở cho khách |
| `VTON_DAILY_QUOTA` | 10 | Lượt mỗi người mỗi 24 giờ |
| `VTON_RETENTION_HOURS` | 24 | Thời gian giữ ảnh |
| `VTON_MAX_ATTEMPTS` | 2 | Số lần thử |
| `VTON_SERVICE_TIMEOUT_SECONDS` | 3600 | Thời gian chờ mô hình |
| `VTON_STALE_PROCESSING_MINUTES` | 75 | Ngưỡng coi là treo |
| `VTON_QUEUE_NAME` | `vton` | Tên hàng đợi |
| `VTON_RESULT_CACHE` | `true` | Đọc cache dựng sẵn |

Worker thử đồ chạy trên máy, không nằm trong Docker Compose. Thứ tự bật: [CHAY_DU_AN.md](CHAY_DU_AN.md).

## 8. Đã thử và giới hạn

**Ảnh mẫu, Space công khai, không token, ngày 2026-12-14:**

| Ảnh | `segmentation_free` | Thời gian | Kết quả |
|---|---|---|---|
| Nữ + sơ mi nam (Oxford) | `true` | 29,8 giây | Áo ôm dáng nữ nhưng vạt áo chồng lấn vào quần |
| Cùng cặp ảnh | `false` | 45,0 giây | Sơ vin gọn, quần giữ nguyên |

Mặc định chọn `false` theo một cặp ảnh này; nên thử thêm nhiều ảnh trước khi dùng thật.

**Thời gian đi đâu** (Space công khai, đo ngày 2026-12-14):

| Phần | 30 bước | 10 bước |
|---|---|---|
| Gửi và tải ảnh | khoảng 5 giây | khoảng 5 giây |
| Chờ và sinh ảnh | 25,2 giây | 19,1 giây |
| Tổng | 30,6 giây | 24,5 giây |

Suy ra mỗi bước khoảng 0,3 giây, còn khoảng 16 giây là xếp hàng, cấp GPU và nạp mô hình của Space. Không giảm được từ phía dự án, nên **Space công khai không xuống được 10 giây**. Muốn khoảng 10 giây cần máy GPU riêng giữ sẵn mô hình, rồi trỏ `VTON_FASHN_URL` tới đó (chưa thử).

Cấu hình hiện tại (20 bước, ảnh thu nhỏ) **chưa đo lại trọn vòng** vì hết hạn mức GPU trong ngày. Riêng phần gửi ảnh đo được giảm từ 1,5 xuống 0,9 giây.

**"Tự fit kiểu áo":** mô hình vẽ áo theo dáng người trong ảnh, nên áo sơ mi nam mặc lên nữ được bó eo, thu vai. Không có nút điều khiển độ rộng hay kiểu cắt, và đây không phải gợi ý size thật.

**Giới hạn:**

- Ảnh ra tối đa 576×864.
- Space công khai không có cam kết hoạt động và hạn mức rất ít.
- Ảnh khách rời khỏi hệ thống; câu đồng ý trên giao diện chưa nói rõ điều này.
- Bộ phân vùng cơ thể mà FASHN v1.5 dùng theo [giấy phép NVIDIA SegFormer](https://github.com/NVlabs/SegFormer/blob/master/LICENSE) (chỉ nghiên cứu, đánh giá). Kiểm tra trước khi dùng thương mại.

## 9. Kiểm thử

```powershell
cd backend
$env:REDIS_URL="memory://"; .venv\Scripts\python -m pytest -q
```

Test không gọi mô hình thật (`tests/conftest.py` trỏ `VTON_FASHN_URL` tới địa chỉ giả). Kết quả ngày 2026-12-14: 1293 đạt, 50 bỏ qua.
