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
- [ ] COD bắt đầu `confirmed`, đơn thẻ bắt đầu `pending`. Tối đa 5 đơn `pending` mỗi người.
- [ ] Cùng `Idempotency-Key` và cùng nội dung trả lại đơn cũ; khác nội dung trả 409. Áp dụng cho cả đặt hàng và đặt lại.

## Thanh toán thẻ (Stripe)

- [ ] Chỉ `integrations/stripe_checkout.py` gọi Stripe. Không giữ khóa hay giao dịch DB khi đang chờ Stripe trả lời.
- [ ] Webhook kiểm chữ ký của Stripe; chưa có `STRIPE_WEBHOOK_SECRET` thì từ chối. Không tin nội dung webhook hay việc khách quay về: luôn hỏi lại Stripe.
- [ ] Mọi nơi ghi nhận tiền đi qua `record_payment`. Ghi lần thứ hai không đổi gì và không gửi thêm email.
- [ ] Mỗi đơn có tối đa một trang thanh toán. Lệnh mở trang và hoàn tiền kèm khóa chống trùng lấy từ mã đơn, và chỉ dùng dữ liệu đã lưu cùng đơn: Stripe từ chối khóa cũ đi với nội dung khác.
- [ ] Đơn thẻ chỉ được hủy hay hết hạn khi trang thanh toán đã đóng hoặc tiền đã hoàn; `apply_order_transition` chặn trường hợp còn lại.
- [ ] Không hồi sinh đơn đã hết hạn hoặc đã hủy. Tiền đến trễ hay sai số tiền vào diện đối soát, admin phải tìm thấy được.
- [ ] Khóa Stripe không có trong code, log hay câu trả lời API. Khóa thật bị từ chối khi `APP_ENV` khác `production`.
- [ ] `APP_ENV` chỉ nhận bốn tên trong `config.py`; tên khác thì ứng dụng không khởi động.
- [ ] Đơn VietQR cũ vẫn đọc được: danh sách, trang đơn, trang admin.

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
