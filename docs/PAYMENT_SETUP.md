# Cài đặt thanh toán thẻ (Stripe sandbox)

Khách trả thẻ trên trang của Stripe, nên số thẻ không đi qua máy chủ của shop. COD vẫn chạy như cũ, kể cả khi chưa cài Stripe. Cài xong thì xem kịch bản trình diễn ở [DEMO_PAYMENTS.md](DEMO_PAYMENTS.md).

## Bạn cần cung cấp gì

| Biến | Lấy ở đâu | Bắt buộc? |
|---|---|---|
| `STRIPE_SECRET_KEY` | Stripe Dashboard đang ở sandbox, **Developers > API keys**, dòng **Secret key**, bắt đầu bằng `sk_test_` | Có. Thiếu thì shop chỉ bán COD |
| `STRIPE_WEBHOOK_SECRET` | Lệnh `stripe listen` ở bước 3 in ra, bắt đầu bằng `whsec_` | Không. Thiếu thì trang đơn và worker tự hỏi Stripe |
| `STOREFRONT_URL` | Địa chỉ khách mở shop, mặc định `http://localhost:3000` | Chỉ khi đổi địa chỉ hoặc cổng |

Không cần khóa công khai `pk_test_`. Không đưa khóa bí mật vào code, tài liệu, chat hay GitHub. Lỡ để lộ thì vào **API keys**, bấm **⋯** cạnh khóa, chọn **Rotate key**, đặt **Expiration** là **Now** rồi dùng khóa mới.

## Bước 1: điền khóa

Điền vào đúng file mà chương trình đọc:

| Cách chạy | File |
|---|---|
| Cả hệ thống bằng Docker | `.env` ở thư mục gốc |
| API chạy trên máy, `arq_worker` trong Docker | Cả `backend/.env` và `.env` ở thư mục gốc |

Phải có cả tên biến và dấu `=` như dưới đây. Dán mỗi khóa thì chương trình không đọc được:

```
STRIPE_SECRET_KEY=sk_test_...
```

## Bước 2: chạy lại

Docker, từ thư mục gốc. Lệnh này cũng cài thư viện `stripe` và chạy migration:

```powershell
docker compose up --build -d --wait
```

API chạy trên máy, từ thư mục `backend`:

```powershell
.venv\Scripts\python.exe -m pip install --require-hashes -r requirements-dev-windows-lock.txt
.venv\Scripts\python.exe -m alembic upgrade head
.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

Tới đây đã trả thẻ được. Thử một đơn bằng thẻ `4242 4242 4242 4242`: trả xong, trang đơn phải báo "Payment successful".

## Bước 3 (không bắt buộc): webhook

Webhook là cách Stripe chủ động báo cho shop ngay khi có tiền, kể cả khi khách đóng trình duyệt lúc vừa trả xong. Không có nó, đơn vẫn được ghi nhận khi khách mở lại trang đơn, hoặc khi worker kiểm tra lúc hết hạn trả.

Trên máy cá nhân, Stripe CLI chuyển tiếp các lời báo đó. Đăng nhập một lần rồi để cửa sổ này mở suốt buổi demo:

```powershell
stripe login
```

```powershell
stripe listen --events checkout.session.completed --forward-to localhost:8000/api/v1/orders/stripe-webhook
```

Dòng đầu tiên in ra `whsec_...`. Điền vào `STRIPE_WEBHOOK_SECRET`, cùng file với khóa ở bước 1, rồi chạy lại API. Bật lại `stripe listen` lần sau thì giá trị này vẫn giữ nguyên.

## Lỗi hay gặp

| Thấy gì | Vì sao | Làm gì |
|---|---|---|
| API không khởi động, báo `STRIPE_SECRET_KEY must be the secret key` | Điền nhầm khóa công khai `pk_test_` | Dùng khóa `sk_test_` |
| API không khởi động, báo `is a live key` | Đó là khóa thu tiền thật | Chuyển Dashboard sang sandbox rồi lấy khóa `sk_test_` |
| Chọn thẻ rồi đặt hàng, báo "Card payment is not available right now" | Chưa có khóa, khóa sai hoặc mất mạng | Xem log API. Có `AuthenticationError status=401` là sai khóa. Không có dòng `Stripe call failed` nào là API chưa đọc được khóa |
| Ô thẻ bị mờ | Tổng đơn dưới 15.000 ₫ hoặc trên 999.999.999 ₫ | Đổi giỏ hàng hoặc dùng COD |
| Trả xong, trình duyệt mở một địa chỉ không có gì | `STOREFRONT_URL` khác địa chỉ đang chạy shop | Sửa cho khớp rồi chạy lại API |
| `stripe listen` hiện `[503]` | API chưa có `STRIPE_WEBHOOK_SECRET` | Điền rồi chạy lại API |
| `stripe listen` hiện `[400]` | `whsec_` trong `.env` không phải của lệnh đang chạy | Chép lại giá trị lệnh vừa in |
| Đơn quá hạn mà vẫn "Pending" | `arq_worker` tắt, hoặc worker không có khóa Stripe | `docker compose logs arq_worker`. Worker đọc `.env` ở thư mục gốc |
| Đơn đang chờ từ trước báo "This order can no longer be paid by card" | Đã đổi sang sandbox khác, Stripe không biết đơn cũ | Hủy đơn đó rồi đặt lại |
| Admin hủy đơn đã trả thì báo "Stripe did not refund this payment" | Stripe từ chối hoàn, hoặc đơn được trả ở sandbox khác | Xem khoản tiền trong Stripe Dashboard. Đơn trả ở sandbox cũ chỉ hủy được khi dùng lại khóa của sandbox đó |

## Chống trùng (idempotency)

Làm lại một việc bao nhiêu lần cũng chỉ có một kết quả:

| Việc bị lặp | Cách chặn |
|---|---|
| Khách bấm đặt hàng hai lần, hoặc rớt mạng rồi gửi lại | Trình duyệt gửi cùng một `Idempotency-Key`. Shop trả lại đơn cũ, không giữ hàng lần nữa. Cùng khóa mà khác nội dung thì báo 409 |
| Shop hỏi lại trang thanh toán của một đơn | Khóa `checkout-<mã đơn>` gửi kèm sang Stripe. Mỗi đơn chỉ có một trang, nên không trả được hai lần |
| Webhook, trang đơn và worker cùng báo một khoản tiền | Shop khóa đơn rồi mới ghi. Lần đầu đổi trạng thái và gửi email, các lần sau trả lời `already_processed`. Database còn có khóa duy nhất trên mã giao dịch |
| Admin hủy một đơn đã trả hai lần, hoặc hỏng giữa chừng | Khóa `refund-<mã đơn>` gửi kèm sang Stripe, nên tiền chỉ hoàn một lần |

Webhook chỉ là lời nhắc. Shop luôn hỏi lại Stripe trạng thái thật của khoản tiền rồi mới ghi, nên báo sai thứ tự cũng không làm hỏng đơn.

## Giới hạn

- Chỉ dùng để thử. Stripe chưa mở tài khoản cho doanh nghiệp ở Việt Nam ([danh sách nước](https://stripe.com/global), xem ngày 31/12/2026), và shop từ chối khóa thật khi `APP_ENV` khác `production`.
- Giá tính bằng VND. Trang Stripe hiện đúng số tiền VND, không tự đổi sang tiền khác.
- Đầu trang Stripe luôn hiện TrueLook. Tên trên thẻ trình duyệt, ở bước 3D Secure và trên biên lai của Stripe là tên tài khoản Stripe; đổi ở ô **Business name** trong [Business details](https://dashboard.stripe.com/settings/business-details).
- Hoàn tiền bằng cách hủy đơn ở trang admin, luôn hoàn cả đơn. Khoản hoàn làm thẳng trong Stripe Dashboard không tự hiện trong shop.
- Đơn chờ trả giữ hàng `ORDER_EXPIRE_MINUTES` phút, mặc định 30. API và `arq_worker` phải dùng cùng một giá trị; Compose đã truyền cho cả hai.
