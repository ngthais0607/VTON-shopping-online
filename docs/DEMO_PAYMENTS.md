# Thanh toán demo

COD là lựa chọn mặc định. Với đơn VietQR có ba cách làm cho đơn chuyển sang đã trả mà không cần tiền thật, xếp từ dễ nhất.

## Tự thanh toán sau 15–30 giây

Khách chọn VietQR, trang hiện mã QR. Hết số giây đã đặt, đơn tự chuyển sang đã trả và trang tự báo "Payment successful". Không có tiền thật và không cần API key: worker tạo một giao dịch giả (mã `DEMO-…`) rồi cho đi qua đúng phần xử lý webhook của shop.

1. Thêm vào `.env` ở thư mục gốc. Docker Compose đọc file này, không đọc `backend/.env`:

   ```
   DEMO_AUTO_PAY_SECONDS=20
   ```

   Cùng file đó, `APP_ENV` phải khác `production` và `VIETQR_WEBHOOK_SECRET` không được rỗng.
2. Dựng lại container:

   ```powershell
   docker compose up --build -d --wait
   ```
3. Đặt thử một đơn VietQR rồi để yên. Đơn vẫn chờ mãi thì xem `docker compose logs arq_worker`.

API chạy trên máy còn `arq_worker` chạy trong Docker thì đặt biến này ở cả hai nơi: `backend/.env` cho API, `.env` gốc cho worker. Thiếu một bên thì đơn đứng yên mà không báo lỗi.

Demo xong thì đặt lại `0`. Khi biến này còn bật, mọi đơn VietQR đều thành đã trả dù không ai chuyển tiền. `APP_ENV=production` luôn tắt nó.

Ảnh mã QR do VietQR.io vẽ, nên máy dùng để demo cần có mạng. Muốn quét ra tài khoản có thật, điền `VIETQR_BANK_ID`, `VIETQR_BANK_NAME`, `VIETQR_ACCOUNT_NO` và `VIETQR_ACCOUNT_NAME` của mình vào `.env` gốc. Khi đó mã là thật: người xem quét rồi bấm chuyển là chuyển tiền thật.

## Giả lập ngân hàng báo tiền về

Gửi thẳng một thông báo chuyển khoản giả tới webhook của shop. Dùng khi muốn cho xem phần kiểm tra của webhook. Đặt `DEMO_AUTO_PAY_SECONDS=0` trước, nếu không đơn có thể đã tự trả trước khi bạn gửi.

1. Đặt một đơn VietQR và để cửa sổ mã QR mở. Hai nút "Copy Transfer Memo" và "Copy Amount" cho nội dung chuyển khoản và số tiền.
2. Tạo file `webhook.json` ở thư mục gốc, điền hai giá trị đó vào. Mỗi lần chuyển khoản dùng một `transaction_id` mới:

   ```json
   {
     "transaction_id": "demo-transfer-001",
     "amount": 250000,
     "content": "NOI_DUNG_CHUYEN_KHOAN"
   }
   ```
3. Gửi đi. Hai lệnh này lấy secret từ `.env` ở thư mục gốc; đổi `API_PORT` thì thay `8000` theo:

   ```powershell
   $webhookSecret = ((Get-Content .env | Where-Object { $_ -match '^VIETQR_WEBHOOK_SECRET=' } | Select-Object -Last 1) -split '=', 2)[1].Trim()
   curl.exe --fail-with-body -X POST http://localhost:8000/api/v1/orders/vietqr-webhook -H "Content-Type: application/json" -H "X-Webhook-Secret: $webhookSecret" --data-binary '@webhook.json'
   ```

| Gửi gì | Kết quả |
|---|---|
| Đúng số tiền, đúng nội dung | Đơn chuyển sang đã trả, câu trả lời có mã đơn |
| Lại cùng `transaction_id` | `already_processed`, không ghi thêm tiền |
| Thiếu hoặc sai `X-Webhook-Secret`, hoặc secret trong `.env` rỗng | HTTP 401 |
| Thêm `account_number` khác `VIETQR_ACCOUNT_NO` | Bị từ chối, mã `account_mismatch`. `APP_ENV=production` bắt buộc có trường này |

## Admin xác nhận bằng tay

Admin mở đơn VietQR đang chờ ở trang Orders, so nội dung chuyển khoản và số tiền với sao kê, rồi đánh dấu đã trả. Đây là cách dùng khi bán thật, vì shop chưa nối với ngân hàng. Khách đóng cửa sổ QR không có nghĩa là đã trả.
