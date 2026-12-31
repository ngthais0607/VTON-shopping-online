# Review: <chủ đề> (YYYY-MM-DD)

- Phạm vi: <thư mục, nhánh, commit; có gồm thay đổi chưa commit không>
- Đã chạy: <lệnh và kết quả thật>
- Chưa kiểm tra: <phần bỏ qua và lý do>

## Kết luận

<2-3 câu: tình trạng chung và việc nên làm trước>

## Phát hiện

### [Mức độ] <Tiêu đề nêu thẳng lỗi>

- Vị trí: `đường/dẫn/file.py:dòng`
- Độ chắc chắn: đã tái hiện | xác nhận qua đọc code | nghi ngờ
- Tình huống: <đầu vào hoặc trạng thái → kết quả sai>
- Ảnh hưởng: <ai chịu, hậu quả gì>
- Đề xuất: <cách sửa nhỏ nhất và test cần thêm>

Mức độ:

- **Nghiêm trọng**: mất tiền, lộ dữ liệu, mất dữ liệu.
- **Cao**: sai nghiệp vụ hoặc hỏng luồng chính.
- **Vừa**: lỗi ở tình huống ít gặp, hiệu năng kém rõ rệt.
- **Thấp**: dọn dẹp, dễ đọc, dễ bảo trì.

Sắp theo mức độ giảm dần. Không có phát hiện thì ghi rõ là không có.
