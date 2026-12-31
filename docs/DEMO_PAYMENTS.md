# Demo thanh toán thẻ

Cài đặt trước theo [PAYMENT_SETUP.md](PAYMENT_SETUP.md). Mọi bước dưới đây chạy trong sandbox của Stripe, không có tiền thật.

## Thẻ thử

| Số thẻ | Kết quả |
|---|---|
| `4242 4242 4242 4242` | Trả được |
| `4000 0000 0000 0002` | Bị từ chối |
| `4000 0000 0000 9995` | Bị từ chối vì không đủ tiền |
| `4000 0025 0000 3155` | Phải qua bước xác thực 3D Secure |

Ngày hết hạn là một tháng bất kỳ trong tương lai, CVC là ba số bất kỳ, tên và email gõ gì cũng được. Không dùng thẻ thật.

## Các tình huống nên cho xem

### 1. Trả thành công

1. Đăng nhập tài khoản khách, vì shop không nhận đơn khi chưa đăng nhập. Bỏ hàng vào giỏ (tổng từ 15.000 ₫), vào trang thanh toán, chọn **Credit or debit card** rồi **Place order**.
2. Trang Stripe hiện tên TrueLook và đúng số tiền VND. Nhập thẻ `4242…` ở khung **Card** rồi bấm **Pay**. Nút Apple Pay phía trên, nếu có, thì bỏ qua.
3. Trình duyệt quay về trang đơn. Đơn báo "Payment successful" mà không cần ai xác nhận.
4. Ở trang admin **Orders**, đơn hiện `Card · Paid`. Trong Stripe Dashboard, mục **Transactions** có khoản tiền tên "TrueLook order #…".

Shop soạn hai email cho đơn này: xác nhận đơn và đã nhận tiền. Mặc định Docker chỉ ghi chúng ra log, xem bằng `docker compose logs arq_worker`. Muốn gửi thật thì đặt `EMAILS_CONSOLE_LOG=false` và điền SMTP theo `README.md`.

### 2. Thẻ bị từ chối

Dùng thẻ `4000 0000 0000 0002`: trang Stripe báo thẻ bị từ chối, đơn vẫn chờ. Nhập lại thẻ `4242…` ngay trên trang đó là trả được.

### 3. Bỏ dở rồi trả sau

Ở trang Stripe bấm mũi tên quay lại. Trang đơn hiện đồng hồ đếm ngược và nút **Pay now**. Bấm nút đó mở lại đúng trang thanh toán cũ. Mã đơn không đổi, hàng không bị giữ hai lần.

### 4. Bấm hai lần không ra hai đơn

Trong Postman, mở **Orders > Checkout multi-item cart**, chọn một `variant_id` còn hàng và gửi hai lần liền với cùng `Idempotency-Key`. Hai câu trả lời có cùng mã đơn và cùng `checkout_url`; hàng chỉ bị giữ một lần. Đổi số lượng mà giữ nguyên khóa thì nhận lỗi 409 `idempotency_key_conflict`.

### 5. Hoàn tiền

Ở trang admin **Orders**, bấm **Update** cạnh đơn đã trả, rồi **Cancel order**. Hộp xác nhận nói rõ số tiền sẽ hoàn. Bấm **Yes, cancel order**: đơn hiện `Card · Refunded`, hàng trở lại kho, trang đơn của khách báo đã hoàn tiền, và khoản tiền trong Stripe Dashboard chuyển sang **Refunded**.

### 6. Webhook báo lặp

Cần `stripe listen` đang chạy (bước 3 của phần cài đặt). Trả một đơn, chép mã `evt_…` mà lệnh đó in ra, rồi gửi lại:

```powershell
stripe events resend evt_...
```

Shop vẫn trả lời 200 nhưng không ghi thêm tiền và không gửi thêm email.

### 7. Hết hạn

Đơn không trả sẽ tự đóng sau 30 phút và nhả hàng. Muốn thấy nhanh, đặt `ORDER_EXPIRE_MINUTES=2` trong `.env` rồi chạy lại API và `arq_worker`; worker kiểm tra mỗi phút. Khi đơn đóng, trang Stripe của nó cũng đóng theo, nên không ai trả nhầm vào đơn đã hết hạn.

## Khi demo mà mất mạng

Trang trả thẻ cần Internet. Không có mạng thì dùng COD: đặt hàng, rồi admin bấm **Update** và chọn lần lượt **Mark as shipped**, **Mark as delivered**, **Mark as paid**.
