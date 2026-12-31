# Checklist review

Các quy tắc dưới đây lấy từ code và từ các lần rà soát. Code vi phạm là một phát hiện; quy tắc đã lỗi thời cũng vậy.

## Tồn kho và đơn hàng

- [ ] Tồn khả dụng = `stock_quantity - reserved_quantity - sold_quantity`. `stock_quantity` gồm cả hàng đã bán, nên không phải số đếm được trên kệ; số đếm gửi qua `counted_quantity`.
- [ ] Khóa biến thể trước (tăng dần theo ID), rồi mới tới người dùng, sản phẩm hoặc đơn hàng.
- [ ] Khóa một dòng đã nạp trong phiên thì thêm `.populate_existing()`; thiếu nó SQLAlchemy giữ giá trị cũ.
- [ ] Mọi lần đổi trạng thái đi qua `apply_order_transition`; không gán thẳng `order.status` ở nơi khác.
- [ ] Đơn COD thu tiền sau khi gửi hàng chỉ đặt `paid_at`, giữ nguyên trạng thái. Xét đã thu tiền bằng `is_order_paid`, không suy từ `status`.
- [ ] Giá và tồn kho tính ở server. Giá đổi trả 409 `cart_price_changed` trước khi giữ hàng.
- [ ] `order_items` lưu bản chụp tên, SKU, giá; sửa sản phẩm không làm đổi đơn cũ.
- [ ] COD bắt đầu `confirmed`, VietQR bắt đầu `pending`. Tối đa 5 đơn `pending` mỗi người.
- [ ] Cùng `Idempotency-Key` và cùng nội dung trả lại đơn cũ; khác nội dung trả 409.

## Thanh toán VietQR

- [ ] Webhook so secret bằng `hmac.compare_digest`; secret rỗng thì từ chối.
- [ ] Giao dịch trùng không ghi nhận hai lần.
- [ ] Không hồi sinh đơn đã hết hạn hoặc đã hủy. Chuyển khoản trễ, trùng, sai số tiền vào diện đối soát.
- [ ] Tiền đã vào mà không khớp đơn, hoặc đơn đã thu tiền bị hủy, vẫn phải có chỗ để admin thấy và xử lý.
- [ ] `DEMO_AUTO_PAY_SECONDS` không có tác dụng ở production. `APP_ENV` chỉ nhận bốn tên trong `config.py`; tên khác thì ứng dụng không khởi động.

## Tài khoản và quyền truy cập

- [ ] Endpoint admin dùng `get_current_admin`; dữ liệu cá nhân kiểm tra đúng chủ sở hữu.
- [ ] Đăng xuất và đổi mật khẩu thu hồi phiên tương ứng.
- [ ] Tên đăng nhập mới chỉ gồm chữ không dấu, số và `. _ -`. Đăng nhập bằng chuỗi có `@` chỉ tìm theo email.
- [ ] Access token chỉ ở bộ nhớ frontend; refresh token ở cookie HttpOnly.
- [ ] Tra cứu đơn công khai có che tên và số điện thoại.
- [ ] Giới hạn kích thước request đặt ở middleware (`request_limits.py`) hoặc proxy: FastAPI đọc hết body trước khi kiểm tra đăng nhập.

## Thử đồ ảo

- [ ] Có sự đồng ý của khách trước khi gửi ảnh ra ngoài.
- [ ] Ảnh người và kết quả là riêng tư, trả về `private, no-store`, bị xóa khi hết hạn lưu.
- [ ] `processor_key` gắn với địa chỉ engine và thời hạn lưu; đổi một trong hai thì khách phải đồng ý lại.
- [ ] Worker đổi trạng thái tác vụ qua `_transition` (đối chiếu `attempts`), để job cũ không ghi đè job mới.
- [ ] Mỗi người một tác vụ đang chạy, có hạn mức ngày.
- [ ] Việc chạy lâu ở `vton_worker`, không chung worker với email và hết hạn đơn.

## Chất lượng code và hiệu năng

- [ ] Router mỏng, nghiệp vụ ở service, dịch vụ ngoài ở `integrations/`.
- [ ] Không N+1; danh sách có phân trang; chỉ kiểm tra tồn tại thì không tải cả tập dữ liệu.
- [ ] Không giữ khóa DB khi làm việc chậm (băm mật khẩu, gọi mạng).
- [ ] Hàm `async` không gọi thẳng I/O đồng bộ.
- [ ] Ghi dữ liệu xong thì xóa cache catalog/dashboard liên quan.
- [ ] Chữ hiển thị cho khách và admin, email và thông báo lỗi viết bằng tiếng Anh. Comment và tài liệu được viết tiếng Việt.
- [ ] Unit test chạy SQLite, còn hệ thống thật dùng MariaDB: khóa, collation, `NaN/inf`, thứ tự dòng khi thiếu `ORDER BY` và ràng buộc cần xem riêng.

## Vận hành

- [ ] Đổi model thì có migration, chạy được cả lên và xuống.
- [ ] Biến môi trường mới có trong `.env.example`, `docker-compose.yml` và README.
- [ ] Một bản ghi lỗi không làm kẹt cả lô trong job định kỳ.
- [ ] ARQ chỉ chạy lại job khi job ném `Retry` hoặc worker bị dừng. Lỗi thường làm mất job dù có `max_tries`.
- [ ] Mỗi tiến trình (API, từng worker) gọi `configure_logging()`; thiếu nó thì log `app.*` mức INFO không hiện.
- [ ] Next.js, MariaDB và MinIO đang dùng phiên bản còn được vá bảo mật.
- [ ] API đổi thì `frontend/lib/types.ts` và collection Postman đổi theo.
