# Sao lưu và khôi phục database

`.github/scripts/demo_backup.py` chép database của shop đang chạy bằng Docker ra một file SQL, và nạp file đó vào một database mới. Chạy các lệnh dưới đây ở thư mục gốc.

## Sao lưu

Nên sao lưu trước khi demo và trước khi chạy migration.

```powershell
python .github/scripts/demo_backup.py backup demo-backups/truelook-20261223.sql
```

File gồm toàn bộ bảng và dữ liệu: tài khoản, sản phẩm, tồn kho, đơn hàng, phiên bản migration. Script không ghi đè file đã có, nên mỗi lần đặt một tên mới.

Git bỏ qua thư mục `demo-backups/`, nên chuyển máy thì tự chép theo. File có thông tin khách hàng: đừng đưa lên GitHub hay gửi cho người khác.

## Khôi phục

Nạp vào một database **mới**. Script từ chối tên đã có, nên dữ liệu shop đang dùng không bị đụng tới:

```powershell
python .github/scripts/demo_backup.py restore demo-backups/truelook-20261223.sql --database truelook_restore
```

Muốn shop chạy trên bản vừa khôi phục:

1. Cho tài khoản của ứng dụng quyền dùng database đó:

   ```powershell
   docker compose exec mariadb sh -c 'echo GRANT ALL ON truelook_restore.\* TO $MARIADB_USER | mariadb -uroot -p$MARIADB_ROOT_PASSWORD'
   ```
2. Trong `.env` ở thư mục gốc, đổi `MARIADB_DATABASE` thành `truelook_restore`. Nếu file đó có dòng `DATABASE_URL` thì đổi cả tên database ở cuối dòng ấy.
3. Khởi động lại. Migration chạy trước API, nên file sao lưu cũ cũng được nâng lên cấu trúc hiện tại:

   ```powershell
   docker compose up -d --wait
   ```

Database ban đầu vẫn còn. Muốn quay lại thì đổi `MARIADB_DATABASE` về tên cũ rồi chạy lại bước 3.

## Ảnh không nằm trong file SQL

Ảnh nằm trong MinIO, ở volume `minio_data`. `docker compose down` giữ nguyên volume; thêm `--volumes` là xóa cả ảnh lẫn database.

Sao lưu ảnh thì chỉ chép thư mục `products/` trong bucket `product-images`. Đừng chép `vton/people/` và `vton/results/`: đó là ảnh của khách, shop đã hứa xóa sau 24 giờ.
