# Ghi chú lệnh chạy TrueLook (dev + VTON)

## Thứ tự bật

1. Mở Docker Desktop.
2. Hạ tầng (thư mục gốc):
   ```powershell
   docker compose up -d mariadb redis minio arq_worker
   ```
   Docker không còn dịch vụ `vton_worker`; worker try-on chạy trên máy (bước dưới).
3. API (thư mục `backend`):
   ```powershell
   fastapi dev app/main.py
   ```
4. Worker VTON (terminal riêng, thư mục `backend`):
   ```powershell
   .venv\Scripts\python.exe -m arq app.vton_worker.WorkerSettings
   ```
   Không bật thì task try-on nằm ở "queued" mãi.
5. Frontend (thư mục `frontend`):
   ```powershell
   pnpm run dev
   ```
   Mở http://localhost:3000

## Cấu hình VTON

Chỉ có một mô hình: FASHN VTON v1.5, gọi qua app Gradio. Không cần cấu hình gì để chạy với Space công khai. Tùy chọn trong `backend/.env`:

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

## Tắt

- Ctrl+C ở từng terminal (API, worker, frontend).
- `docker compose stop` để tắt hạ tầng.

## Lưu ý

- Cần mạng: không có mô hình chạy tại máy.
- Chạy toàn bộ bằng `docker compose up -d` chưa có worker try-on; worker này chạy trên máy.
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
