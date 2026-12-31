# Ghi chú lệnh chạy TrueLook (dev + VTON)

## Thứ tự bật

1. Mở Docker Desktop.
2. Hạ tầng (thư mục gốc):
   ```powershell
   docker compose up -d mariadb redis minio arq_worker
   ```
   Các bước sau dùng API và worker thử đồ chạy trên máy. Nếu chạy toàn bộ bằng `docker compose up --build -d --wait`, Compose đã khởi động cả hai worker và frontend, có thể bỏ qua bước 3–5.

   Hai worker: `arq_worker` lo email và đơn hàng, `vton_worker` vẽ ảnh thử đồ. Chi tiết: [VTON_2D.md, mục 3](VTON_2D.md#3-hai-worker-đóng-vai-trò-gì).
3. API (thư mục `backend`):
   ```powershell
   fastapi dev app/main.py
   ```
4. Worker VTON (terminal riêng, thư mục `backend`):
   ```powershell
   .venv\Scripts\python.exe -m arq app.vton_worker.WorkerSettings
   ```
   Không bật thì ảnh thử đồ chờ ở "queued" tới khi bật lên.
5. Frontend (thư mục `frontend`):
   ```powershell
   pnpm run dev
   ```
   Mở http://localhost:3000

## Dựng lại Docker từ đầu

Chạy tại thư mục gốc sau khi chuẩn bị `.env`. Dùng một tên mới cho bộ nhớ đệm Go của MinIO để kiểm tra cả bước tải và biên dịch. Lệnh build không xóa dữ liệu MariaDB, Redis hay MinIO.

```powershell
$cacheName = [guid]::NewGuid().ToString("N")
docker compose --progress plain build --pull --no-cache --build-arg "BUILDKIT_CACHE_MOUNT_NS=$cacheName"
```

Sau khi build thành công, dùng `docker compose up --no-build -d --wait` để chạy đúng các image vừa dựng. Bước này chạy migration và có thể thay thế các container đang hoạt động của dự án. Dùng `docker compose ps --all` để kiểm tra. Dịch vụ `migrate` phải kết thúc với mã 0.

Backend tải các gói tối đa ba lượt, kiểm tra SHA-256 theo `backend/requirements-lock.txt`, rồi cài ngoại tuyến và kiểm tra lại hash. Nếu log có `Got e3b0c44298fc…` thì dữ liệu nhận được là tệp rỗng. Nếu cả ba lượt đều lỗi, kiểm tra đường truyền, proxy hoặc nguồn gói theo tên tệp trong log. Giữ nguyên `--require-hashes` và chỉ cập nhật tệp khóa khi đã xác minh thay đổi phụ thuộc.

## Cấu hình VTON

Chỉ có một mô hình: FASHN VTON v1.5, gọi qua app Gradio. Không cần cấu hình gì để chạy với Space công khai. Tùy chọn trong `backend/.env` (chạy toàn bộ bằng Docker thì trong `.env` ở thư mục gốc):

```
VTON_FASHN_URL=https://fashn-ai-fashn-vton-1-5.hf.space
VTON_HF_TOKEN=
VTON_CLOTH_TYPES=upper,lower,overall
```

- Ảnh khách được gửi tới máy trong `VTON_FASHN_URL`.
- Space công khai chỉ cho vài ảnh một ngày; `VTON_HF_TOKEN` tăng hạn mức.

## Kiểm tra nhanh

```powershell
docker ps                                   # mariadb, redis, minio phải healthy
curl http://localhost:8000/api/v1/vton/products/1/eligibility   # engine phải là "fashn-v1.5"
```

## Demo thanh toán VietQR

Đặt `DEMO_AUTO_PAY_SECONDS=20` trong `.env` ở thư mục gốc, và trong cả `backend/.env` nếu chạy API trên máy như bước 3. Đơn VietQR hiện mã QR rồi tự thành đã trả sau 20 giây. Chi tiết: [DEMO_PAYMENTS.md](DEMO_PAYMENTS.md).

## Tắt

- Ctrl+C ở từng terminal (API, worker, frontend).
- `docker compose stop` để tắt hạ tầng.

## Lưu ý

- Cần mạng: không có mô hình chạy tại máy.
- Kiểm tra worker thử đồ trong Docker bằng `docker compose exec vton_worker arq --check app.vton_worker.WorkerSettings`. Nếu dùng API và worker ở hai môi trường khác nhau, giữ cùng cấu hình nơi xử lý ảnh, thời hạn lưu và tên hàng đợi.
- Tài khoản thử: `vtontest@example.com` (nên xóa sau khi demo).
- Cách hoạt động: [VTON_2D.md](VTON_2D.md), [FASHN_VTON_1_5.md](FASHN_VTON_1_5.md).

## Thử áo 3D thân trên (`/store/try-on-3d`)

Áo mẫu chỉ cần frontend. Mở từ trang sản phẩm thì cần thêm API và MinIO để lấy dữ liệu và ảnh. Không gọi mô hình AI. Cách hoạt động: [VTON_3D.md](VTON_3D.md).

```powershell
cd frontend
pnpm install
pnpm dev
```

Mở http://localhost:3000/store/try-on-3d, nhập chiều cao / ngực / eo / vai (hoặc chọn preset), chọn size.

- Kiểm tra: `pnpm vitest run tests/demo-upper` (lưới kín, đúng chiều mặt, vòng đo trên lưới lệch < 1%, áo không xuyên thân).
- Khi đang đổi số đo, ma-nơ-canh dựng lưới thô (1.2 cm); sau 250 ms đứng yên thì dựng lưới mịn (0.85 cm).
- Áo nhỏ hơn người được giữ đúng size, vùng chật ghi trong mục gợi ý size và có thể bật tô đỏ.
