# Hướng dẫn cho agent review dự án

Đọc theo thứ tự:

1. File này: bản đồ dự án và cách làm việc.
2. [PERMISSIONS.md](PERMISSIONS.md): được làm gì, phải hỏi gì, cấm gì.
3. [CHECKLIST.md](CHECKLIST.md): quy tắc nghiệp vụ và điểm cần soi.
4. [REPORT_TEMPLATE.md](REPORT_TEMPLATE.md): mẫu báo cáo.
5. [SESSION_LOG.md](SESSION_LOG.md): các phiên trước đã làm gì; đọc vài mục mới nhất. File này và `docs/reviews/` chỉ lưu trên máy, không đưa lên GitHub; nếu chưa có thì tạo mới.

Nếu tài liệu và code mâu thuẫn, tin code và ghi mâu thuẫn đó thành một phát hiện.

## Dự án

TrueLook: shop quần áo gồm storefront, trang admin, thanh toán COD/VietQR và thử đồ ảo 2D/3D.
Backend FastAPI + SQLAlchemy đồng bộ, MariaDB, Redis/ARQ, MinIO. Frontend Next.js 16, React 19.

| Cần xem | Ở đâu |
|---|---|
| Cấu hình, auth, lỗi, log, rate limit, giới hạn request, cache | `backend/app/core/` |
| Đơn hàng, chuyển trạng thái, webhook VietQR | `backend/app/features/orders/` |
| Sản phẩm, biến thể, tồn kho, ảnh, đánh giá | `backend/app/features/products/` |
| Tài khoản, phiên đăng nhập | `backend/app/features/users/` |
| Thử đồ 2D | `backend/app/features/vton/`, `backend/app/jobs/vton.py` |
| MinIO, hàng đợi, email, VietQR, engine VTON | `backend/app/integrations/` |
| Danh mục, dashboard, health check | `backend/app/features/categories/`, `backend/app/features/dashboard/`, `backend/app/features/health/` |
| Worker email/hết hạn đơn và worker VTON | `backend/app/worker.py`, `backend/app/vton_worker.py`, `backend/app/jobs/` |
| Mẫu email | `backend/app/templates/emails/` |
| Seed tài khoản, giả lập thanh toán | `backend/scripts/` |
| Migration | `backend/alembic/versions/` |
| Trang web, component, API client | `frontend/app/`, `frontend/components/`, `frontend/lib/` |
| Thử đồ 3D | `frontend/lib/demo-upper/`, `frontend/components/demo-upper/` |
| CI và smoke test | `.github/workflows/ci.yml`, `.github/scripts/` |
| Collection Postman | `postman/` |

Tài liệu nền: `README.md`, `docs/PAYMENT_SETUP.md`, `docs/MIGRATION_NOTES.md`, `docs/VTON_2D.md`, `docs/VTON_3D.md`.

## Cách review

1. Chạy `git status` và `git diff`. Repo có thể đang có thay đổi chưa commit của người khác: coi đó là code cần review, không phải rác.
2. Đọc hết luồng liên quan: router → service → model → job → test → frontend gọi tới nó.
3. Chạy các kiểm tra được phép trong PERMISSIONS.md.
4. Tự phản biện từng phát hiện: có chỗ khác đã xử lý chưa, có test cố ý cho hành vi đó không.
5. Viết báo cáo theo mẫu. Không sửa code khi chỉ được giao review.

## Trước khi kết thúc phiên

1. Thêm một mục vào SESSION_LOG.md: việc đã xong, cách kiểm chứng, việc còn lại.
2. Nếu phiên này làm một quy tắc trong CHECKLIST.md hoặc một đường dẫn ở bảng trên không còn đúng, sửa đúng dòng đó và ghi vào nhật ký.
3. Không tự nới PERMISSIONS.md; chỉ chủ dự án quyết định việc này.
