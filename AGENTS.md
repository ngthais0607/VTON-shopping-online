# TrueLook

Shop quần áo: backend FastAPI (`backend/`), frontend Next.js (`frontend/`). Cài đặt và cấu hình: xem `README.md`.

## Mỗi phiên

- Bắt đầu: đọc `docs/agent-review/README.md` (bản đồ dự án), `docs/agent-review/PERMISSIONS.md` (quyền hạn) và vài mục mới nhất trong `docs/agent-review/SESSION_LOG.md`.
- Khi review hoặc sửa nghiệp vụ: đối chiếu `docs/agent-review/CHECKLIST.md`.
- Kết thúc: nếu phiên có kết quả, thêm một mục vào `docs/agent-review/SESSION_LOG.md` theo mẫu trong file đó. Chỉ ghi việc đã xong và cách kiểm chứng.

## Khi sửa code

- Lệnh test và lint nằm trong `docs/agent-review/PERMISSIONS.md`. Tùy tải máy, cả bộ test backend chạy 3 đến 11 phút, frontend 1 đến 5 phút: chạy test liên quan trước, cả bộ ở cuối.
- Lỗi đã biết nằm trong báo cáo mới nhất ở `docs/reviews/` (chỉ lưu trên máy). Xem trước khi tìm lại từ đầu.
- DB lưu giờ UTC, không kèm múi giờ. API trả giờ qua `UtcDatetime`; email và chữ hiển thị cho khách phải đổi sang giờ Việt Nam.
- Lỗi nghiệp vụ: ném lớp con của `ApplicationError` có `code`; API trả `{code, message, details}`.
- Đổi luồng trạng thái trong `backend/app/features/orders/domain.py` thì sửa cả `frontend/app/orders/components/quick-status-modal.tsx`.
- Tính năng cho admin chỉ xong khi dùng được trên trang admin. Nếu mới có API, ghi rõ trong `README.md`.
- Tên thương hiệu là TrueLook, không phải LuxeStore. Chỉ giữ tên cũ ở chỗ đọc dữ liệu cũ: `backend/app/features/orders/vietqr_memo.py` và khóa `luxestore_wishlist` trong `frontend/app/store/account/page.tsx`.

Yêu cầu trực tiếp của người dùng được ưu tiên hơn các file trên.
