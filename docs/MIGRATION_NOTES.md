# Migration và dữ liệu

Các revision nằm trong `backend/alembic/versions/`. Head hiện tại là `b6c7d8e9f0a1`.

## Chạy migration

Compose chạy migrate trước API và worker. Kiểm tra bằng `docker compose exec api alembic current`. Khi chạy backend riêng, từ `backend` với cấu hình database đã chuẩn bị, chạy `python -m alembic upgrade head` rồi `python -m alembic current`.

Sao lưu trước khi đổi schema theo [DEMO_BACKUP.md](DEMO_BACKUP.md). Không chạy downgrade trên dữ liệu cần giữ để thử nghiệm.

## Chuỗi revision

| Revision | Thay đổi |
|---|---|
| `6ea70e2e94f1` | Schema ban đầu |
| `c91f8a4e2b10` | Giao hàng, public code, phương thức thanh toán, thời hạn đơn |
| `8f4c2d1a7b90` | Phiên bản refresh token trên user |
| `d4a7c8e91f23` | OrderItem, review và ràng buộc dữ liệu |
| `e5b8c9d0f1a2` | Index truy vấn và fulltext |
| `f7c2a1b9e8d3` | Public code của đơn bắt buộc có giá trị |
| `a1b2c3d4e5f6` | Variant và thuộc tính thời trang |
| `b2c3d4e5f6a7` | Bỏ tồn kho legacy trên product và cột Paddle |
| `c3d4e5f6a7b8` | Lịch sử điều chỉnh tồn kho |
| `d4e5f6a7b8c9` | Loại review trùng và thêm unique constraint |
| `e6f7a8b9c0d1` | Ràng buộc reserved + sold không vượt stock; từ chối dữ liệu sai, không tự sửa |
| `f8a1b2c3d4e5` | Refresh session riêng cho từng thiết bị |
| `a7d3e1f9c2b4` | Bảng `vton_tasks` |
| `b9c8d7e6f5a4` | Cờ bật/tắt thử đồ theo sản phẩm |
| `c1d2e3f4a5b6` | Giá so sánh (compare-at) của sản phẩm |
| `d2e3f4a5b6c7` | Mỗi người dùng chỉ một tác vụ thử đồ đang chạy |
| `e3f4a5b6c7d8` | Thêm hai trường cho phép null là `processor_key` và `expires_at` ở bảng `vton_tasks`. |
| `f4a5b6c7d8e9` | Tạo bảng `order_checkout_requests` để liên kết khóa gửi lại của từng khách với đơn đã tạo. Giữ nguyên dữ liệu đơn hàng cũ. |
| `a5b6c7d8e9f0` | Bỏ 15 chỉ mục thừa, thêm chỉ mục cho danh sách đơn mới nhất. Màu chỉ khác dấu ("Đỏ", "Đô") là hai màu. Database tự từ chối giá trị không thể có và ô trống ở ngày tạo, cờ bật/tắt, cờ đã xóa. |
| `b6c7d8e9f0a1` | Thanh toán có thêm trạng thái `refunded` (đã hoàn tiền). Cột `checkout_url` thành `TEXT`, vì địa chỉ trang thanh toán của Stripe có thể dài hơn 1000 ký tự. |

Chạy migration trước khi dùng giao diện gửi `Idempotency-Key`. Nếu hạ `f4a5b6c7d8e9`, bảng liên kết sẽ bị xóa. Đơn hàng gốc vẫn còn nhưng gửi lại yêu cầu cũ có thể tạo đơn mới. Kiểm tra lịch sử đơn trước khi cho khách gửi lại sau khi hạ revision.

Khi nâng cấp, dừng các worker thử đồ phiên bản cũ rồi chạy `alembic upgrade head` trước khi khởi động API, frontend và worker mới. Tác vụ chờ từ trước đợt nâng cấp thiếu thông tin đồng ý về nơi nhận ảnh sẽ dừng và cần khách gửi lại. Với ảnh cũ chưa có hạn riêng, hệ thống dùng thời hạn lưu hiện hành. Hạ `e3f4a5b6c7d8` sẽ loại bỏ hai cột và làm mất thông tin phê duyệt cùng hạn lưu đã ghi.

## Khi nâng lên `a5b6c7d8e9f0`

MariaDB không hoàn tác được lệnh đổi cấu trúc, nên migration kiểm tra mọi dòng trước. Gặp dòng không hợp lệ, nó dừng, nêu bảng và ID, chưa đổi gì. Sửa các dòng đó rồi chạy lại.

| Thông báo | Cách sửa |
|---|---|
| `payments … must have status IN (…)` | Thường là dữ liệu mẫu tạo trước 25/10/2026, dùng trạng thái `completed`. Đổi thành `paid` |
| `products … must have price >= 0` và các câu tương tự | Sửa giá trị theo điều kiện ghi trong câu |
| `… sees one color_name in product_variants …` | Hai biến thể cùng size có tên màu trông giống nhau nhưng gõ bằng hai kiểu ký tự. Đổi tên hoặc xóa một |

- Ô trống được điền trước khi thành bắt buộc: ngày tạo lấy ngày sửa gần nhất, không có thì lấy lúc chạy migration. Cờ trống thành "tắt": sản phẩm không tự lên kệ và không bị coi là đã xóa.
- Hạ revision này trả lại cấu trúc cũ. Nếu một size đã có hai màu chỉ khác dấu, migration từ chối hạ và nêu ID.
- Cần MariaDB 10.10 trở lên; Compose đang dùng 11.2.

## Khi nâng lên `b6c7d8e9f0a1`

- Đơn VietQR cũ vẫn đọc và xử lý được trong trang admin; chỉ không tạo mới được nữa. Khách có đơn VietQR còn chờ thì bấm "Order again" sau khi đơn hết hạn để trả bằng thẻ.
- Hạ revision này đổi `refunded` về `paid` và xóa các địa chỉ dài hơn 1000 ký tự. Phiên bản ứng dụng trước đó không biết phương thức `stripe`, nên trang có đơn thẻ sẽ lỗi: chỉ hạ khi chưa có đơn thẻ nào.

## Khi sửa model

- Sửa model thì viết migration kèm theo. Quên thì `backend/tests/test_schema_migrations.py` hỏng và nêu chỗ lệch: cột, kiểu, `NULL`, chỉ mục, khóa, `CHECK`. Test không so giá trị mặc định đặt trong database.
- Thêm trạng thái mới cho đơn, thanh toán hoặc thử đồ cũng cần migration, vì database chỉ nhận các trạng thái đã khai báo.
- `alembic revision --autogenerate` không thấy thay đổi ở `CHECK`, phần đó phải tự viết.

## Giới hạn khi mở rộng

- Tồn kho thuộc ProductVariant. Checkout gửi variant_id; OrderItem giữ snapshot tên/size/màu/SKU/giá. Điều chỉnh qua `POST /api/v1/variants/{id}/adjust-stock`, kèm lý do, bằng `delta` (số thêm hay bớt) hoặc `counted_quantity` (số đếm được trong shop). `stock_quantity` là tổng đã nhập, gồm cả hàng đã bán.
- Không dùng create_all thay migration trong runtime. Module mới cần revision và kiểm tra nâng/hạ schema trên database dùng một lần.
- Downgrade qua d4a7c8e91f23 xóa order_items và product_reviews. Review bị dedupe ở d4e5f6a7b8c9 không phục hồi bằng downgrade.
- Revision contract loại cột legacy; kiểm tra preflight và phương án phục hồi trước khi áp dụng dữ liệu cũ.
- Downgrade revision session xóa user_sessions; không kỳ vọng giữ nguyên refresh session.

Kiểm tra MariaDB riêng bằng `backend/.venv/Scripts/python.exe .github/scripts/run_integration.py` từ repo root. Script tạo container/database dùng một lần và tự dọn.
