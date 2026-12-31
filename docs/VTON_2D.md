# VTON 2D: thử đồ trên ảnh bằng FASHN VTON v1.5

Khách tải ảnh chân dung của mình, hệ thống vẽ lại ảnh đó với món đồ đang xem. Vẽ một ảnh thường mất 10 đến 45 giây (số đo ở mục 10), nên API không ngồi chờ. Nó ghi lại yêu cầu, trả lời khách ngay, rồi một **worker** chạy nền làm phần lâu.

Hệ thống chỉ dùng **một mô hình**: [FASHN VTON v1.5](https://github.com/fashn-AI/fashn-vton-1.5) (mã nguồn mở, Apache-2.0).

| Muốn biết | Đọc |
|---|---|
| Chạy từng bước ra sao, worker nào làm gì, hỏng thì sao | Mục 1 đến 4 |
| Tự theo dõi nó chạy trên máy mình | Mục 5 |
| Mô hình, API, điều kiện, cấu hình, giới hạn | Mục 6 đến 12 |
| Từng hàm trong code | [VTON_2D_LUONG_CODE.md](VTON_2D_LUONG_CODE.md) |
| Mô hình thay áo bằng cách nào, làm được gì | [FASHN_VTON_1_5.md](FASHN_VTON_1_5.md), [FASHN_VTON_KHA_NANG.md](FASHN_VTON_KHA_NANG.md) |
| Sơ đồ cho báo cáo | [SO_DO_BAO_CAO.md](SO_DO_BAO_CAO.md) |
| Thử áo trên ma-nơ-canh | [VTON_3D.md](VTON_3D.md) |

## 1. Ai làm gì

![Kiến trúc hệ thống thử đồ trên ảnh](hinh/hinh2_kien_truc_he_thong.png)

| Thành phần | Việc của nó trong một lần thử đồ |
|---|---|
| Trình duyệt | Xin khách đồng ý, gửi ảnh, hỏi trạng thái mỗi 2 giây, hiện kết quả |
| API (`api`) | Kiểm tra yêu cầu, làm sạch ảnh, lưu lại, xếp hàng rồi trả lời ngay. Không bao giờ gọi mô hình |
| MariaDB | Bảng `vton_tasks`, mỗi lần thử là một dòng (gọi là **tác vụ**). Trạng thái ghi ở đây là căn cứ duy nhất |
| Redis | Hàng đợi `vton`. Chỉ chứa ID tác vụ, không chứa ảnh |
| MinIO | Giữ ảnh khách và ảnh kết quả trong thư mục `vton/`, không có link công khai |
| **`vton_worker`** | Lấy ID ra khỏi hàng, nhờ FASHN vẽ, lưu kết quả. Cũng lo cứu tác vụ kẹt và xóa ảnh hết hạn |
| App FASHN | Vẽ ảnh, chạy trên máy ngoài có GPU. Chỉ nhận hai ảnh, loại đồ và vài thông số vẽ |

Dự án còn một worker nữa là `arq_worker`, nhưng nó không tham gia thử đồ. Xem mục 3.

## 2. Một lần thử đồ, từng bước

![Biểu đồ tuần tự một lần thử đồ](hinh/hinh3_bieu_do_tuan_tu.png)

| # | Ai | Làm gì | Trạng thái | Khách thấy |
|---|---|---|---|---|
| 1 | Trang sản phẩm | `GET /products/{id}/eligibility`: ảnh đang xem có thử được không | | Nút "Virtual try-on" |
| 2 | Hộp thoại | `GET /quota`: còn mấy lượt, máy nào nhận ảnh, giữ ảnh bao lâu | | Số lượt còn lại, câu xin đồng ý ghi tên máy nhận ảnh |
| 3 | Hộp thoại | Kiểm tra nhanh cỡ ảnh rồi `POST /tasks`, gửi ảnh kèm sự đồng ý | | "Waiting in queue…" và đồng hồ đếm giây |
| 4 | API | Kiểm tra mọi điều kiện (mục 8). Xoay ảnh đúng chiều và mã hóa lại, nên mất EXIF và GPS | | |
| 5 | API | Lưu ảnh vào MinIO, ghi một dòng vào `vton_tasks`. Khách còn tác vụ đang chạy hoặc hết lượt thì xóa ảnh vừa lưu và báo lỗi | `queued` | |
| 6 | API | Gửi ID vào Redis, trả HTTP 202 kèm ID | `queued` | |
| 7 | `vton_worker` | Lấy ID và giành tác vụ. ID có bị gửi trùng thì cũng chỉ vẽ một lần | `processing` | "Creating your try-on…" |
| 8 | `vton_worker` | Đọc ảnh khách và ảnh đồ từ MinIO. Cặp ảnh đã dựng sẵn cho demo thì lấy luôn, bỏ qua bước 9 | `processing` | |
| 9 | `vton_worker` | Gửi hai ảnh cho FASHN, chờ vẽ, tải ảnh về | `processing` | |
| 10 | `vton_worker` | Kiểm tra ảnh mở được, lưu vào MinIO, đổi trạng thái | `succeeded` | |
| 11 | Hộp thoại | `GET /tasks/{id}` mỗi 2 giây. Thấy `succeeded` thì `GET /tasks/{id}/result` | `succeeded` | Ảnh gốc và ảnh kết quả cạnh nhau |

Ba điều giúp hiểu cách chạy:

- **API và worker không gọi thẳng nhau.** Chúng là hai tiến trình riêng, chỉ gặp nhau ở Redis (có việc mới), MariaDB (đang tới đâu) và MinIO (ảnh).
- **Ghi database trước, gửi Redis sau.** Redis có mất dữ liệu thì tác vụ vẫn còn trong database và worker tìm lại được.
- **Khách đóng hộp thoại thì worker vẫn vẽ tiếp.** Mở lại "Virtual try-on" ở sản phẩm đó là thấy tác vụ đang chạy, hoặc kết quả trong vòng 24 giờ.

## 3. Hai worker đóng vai trò gì

**Worker là gì:** một tiến trình Python chạy nền, trình duyệt không gọi tới được. Nó canh một hàng đợi trong Redis, thấy việc thì lấy ra làm, và tự làm vài việc theo lịch. Cả hai worker dùng chung mã nguồn với API, chỉ khác lệnh khởi động (thư viện ARQ).

```
        ┌─► hàng "vton"       ──► vton_worker ──► FASHN, MinIO, MariaDB
API ────┤                (cùng một Redis)
        └─► hàng "arq:queue"  ──► arq_worker  ──► email, đơn hàng
```

| | `vton_worker` | `arq_worker` |
|---|---|---|
| Vai trò | Thợ vẽ ảnh thử đồ | Lo email và đơn hàng, **không dính tới thử đồ** |
| Lệnh khởi động | `arq app.vton_worker.WorkerSettings` | `arq app.worker.WorkerSettings` |
| Có việc thì làm | Vẽ một ảnh thử đồ | Gửi email xác nhận đơn, email đã nhận tiền, email chào mừng; tự thanh toán đơn VietQR khi demo |
| Làm theo lịch | Mỗi 30 giây tìm tác vụ kẹt. Mỗi giờ, phút thứ 7, xóa ảnh hết hạn | Mỗi phút cho hết hạn các đơn VietQR quá 30 phút chưa trả |
| Số việc cùng lúc | 1 | 10 |
| Một việc chạy tối đa | 61 phút | 1 phút |
| Nếu nó tắt | Khách vẫn gửi được ảnh, nhưng ảnh đứng ở "Waiting in queue…" tới khi nó chạy lại. Ảnh hết hạn cũng chưa được xóa | Thử đồ vẫn chạy. Email, đơn hết hạn và phần tự thanh toán đứng lại tới khi bật lên |

**Vì sao tách làm hai:** vẽ ảnh thì chậm, việc của đơn hàng thì gấp. Nếu chung một worker, ảnh đang vẽ chiếm chỗ và email, đơn hết hạn, phần tự thanh toán phải chờ theo. Tách ra thì token Hugging Face cũng chỉ nằm ở một container.

**Ba việc của `vton_worker`:**

1. **Vẽ ảnh** (`process_vton_task`): bước 7 đến 10 ở mục 2.
2. **Cứu tác vụ kẹt** (`cron_recover_vton_tasks`, mỗi 30 giây). Đây là lưới an toàn:
   - `queued` và đã tạo hơn 30 giây: gửi lại ID vào Redis. ID còn trong hàng thì ARQ bỏ qua, nên không bị vẽ trùng.
   - `processing` hơn 75 phút: worker đã chết đột ngột, không kịp trả tác vụ lại. Còn lượt thì xếp lại, hết lượt thì `failed`.
   - `queued` nhưng không còn được phép gửi ảnh đi: chuyển `failed`. Đó là khi quá hạn lưu, khi máy nhận ảnh đã khác với lúc khách đồng ý, hoặc khi tính năng đã tắt.
3. **Xóa ảnh hết hạn** (`cron_purge_vton_data`, mỗi giờ): xóa ảnh khách và ảnh kết quả quá 24 giờ khỏi MinIO, tối đa 200 tác vụ mỗi lượt. Dòng trong database vẫn giữ để đếm hạn mức. File quá hạn mà không còn dòng nào trỏ tới cũng bị xóa.

Cả ba dùng chung một chỗ làm việc. Trong lúc vẽ một ảnh, ảnh của khách khác và hai việc theo lịch đều chờ tới khi vẽ xong.

## 4. Khi có trục trặc

![Biểu đồ trạng thái của một tác vụ thử đồ](hinh/hinh4_trang_thai_tac_vu.png)

| Chuyện xảy ra | Hệ thống làm gì |
|---|---|
| FASHN báo lỗi, mất mạng hoặc trả lời quá chậm | Về `queued`, lượt quét 30 giây kế tiếp gửi lại. Vẽ tối đa 2 lần, sau đó `failed` |
| FASHN báo hết hạn mức GPU | `failed` ngay, không gửi ảnh đi lần nữa |
| Ảnh không đọc được, ảnh khách hoặc ảnh đồ không còn trong MinIO | `failed` ngay |
| Redis tắt đúng lúc khách gửi | Khách vẫn gửi được, chỉ chờ thêm nhiều nhất 2 giây. Redis chạy lại thì worker tìm thấy tác vụ trong database và vẽ |
| `vton_worker` đang tắt | Tác vụ chờ ở `queued`, bật lên là chạy tiếp. Sau 60 giây hộp thoại báo khách có thể còn người chờ trước, hoặc dịch vụ tạm ngừng và ảnh sẽ tự chạy khi có lại |
| Máy tính ngủ rồi thức dậy | Mỗi việc theo lịch chạy một lần rồi lại theo lịch, không chạy bù từng lượt đã lỡ, nên ảnh của khách không phải xếp sau |
| `vton_worker` bị dừng **giữa lúc đang vẽ** (`docker compose stop`, `restart`, `up --build`) | Tác vụ về `queued` ngay, worker chạy lại là vẽ lại từ đầu. Lần vẽ dở vẫn tính là một trong 2 lần; nếu đó là lần cuối thì `failed` với mã `worker_stopped`. Ảnh vẽ xong và đang lưu thì được lưu nốt |
| `vton_worker` **chết đột ngột** (mất điện, hết bộ nhớ) | Tác vụ kẹt ở `processing`, đủ 75 phút mới được xếp lại. Trong lúc đó khách này không gửi được ảnh khác |
| MinIO tắt đúng lúc khách gửi | Sau tối đa khoảng 10 giây khách thấy "Could not store your photo. Please try again in a moment." Không có tác vụ nào được tạo, không mất lượt |
| Khách bấm "Delete my photo" | Xóa ảnh khách và ảnh kết quả ngay. Lượt đã dùng không được trả lại |
| Quá 24 giờ | API thôi trả ảnh đúng lúc hết hạn. File trong MinIO bị xóa ở lượt dọn kế tiếp |

Vì vậy khởi động lại hay dựng lại Docker không làm kẹt tác vụ. Đúng lúc đang vẽ thì tốn thêm một lần vẽ, hoặc khách phải gửi lại nếu đó là lần cuối. Muốn tránh, xem còn tác vụ nào `processing` không (lệnh ở mục 5) và chờ nó xong.

Danh sách mã lỗi: [VTON_2D_LUONG_CODE.md](VTON_2D_LUONG_CODE.md), mục 6.

## 5. Tự theo dõi nó chạy

Khi shop chạy bằng Docker, mở các lệnh sau ở thư mục gốc rồi thử một ảnh trên trang sản phẩm. Lưu ý: thử thật là gửi ảnh tới FASHN và tốn hạn mức.

Xem hai worker có đang chạy không:

```powershell
docker compose ps vton_worker arq_worker
```

Xem log API và worker thử đồ, chạy liên tục (Ctrl+C để thoát):

```powershell
docker compose logs -f api vton_worker
```

Xem năm tác vụ mới nhất. Giờ trong bảng là UTC, cộng 7 ra giờ Việt Nam:

```powershell
'SELECT LEFT(id, 8) AS id, status, attempts, error_code, created_at, started_at, finished_at FROM vton_tasks ORDER BY created_at DESC LIMIT 5' | docker compose exec -T mariadb sh -c 'mariadb -u$MARIADB_USER -p$MARIADB_PASSWORD $MARIADB_DATABASE -t'
```

Đếm việc đang nằm trong hàng đợi, kể cả việc đang làm:

```powershell
docker compose exec redis redis-cli zcard vton
```

Trong log, một lượt vẽ là hai dòng này:

```
18:41:54:   0.01s → <ID>:process_vton_task('<ID>')          bắt đầu vẽ, đã chờ trong hàng 0,01 giây
18:42:29:  35.03s ← <ID>:process_vton_task ● 'succeeded'    vẽ xong sau 35,03 giây
```

Các dòng khác có thể gặp:

| Trong log | Nghĩa |
|---|---|
| `cron:cron_recover_vton_tasks` mỗi 30 giây | Lượt tìm tác vụ kẹt, không phải lỗi |
| `VTON retryable failure … code=…` rồi `● 'requeued'` | Vẽ hỏng, sẽ thử lại |
| `VTON failed … code=…` rồi `● 'failed'` | Hỏng hẳn |
| `● 'skipped'` | Việc trùng hoặc đã hủy, không làm gì |
| `VTON cache hit` | Lấy ảnh dựng sẵn, không gọi FASHN |
| `VTON recovery re-enqueued count=…` | Vừa gửi lại tác vụ kẹt vào hàng |
| `VTON retention purged count=…` | Vừa xóa ảnh hết hạn |
| `VTON retryable failure … code=worker_stopped`, rồi `cancelled, will be run again` | Worker bị dừng giữa lúc vẽ. Khi chạy lại sẽ thấy `→ … try=2`: đang vẽ lại |
| `VTON deleted a private file without a row` | Vừa xóa một file ảnh quá hạn không còn tác vụ nào trỏ tới |
| `Could not enqueue VTON task; recovery will retry` (log API) | Redis không nhận ID. Worker sẽ tự tìm lại trong database |
| `VTON photo could not be stored` (log API) | MinIO không nhận ảnh, khách đã thấy báo lỗi |

File ảnh nằm trong MinIO (http://localhost:9001), bucket `product-images`: ảnh khách ở `vton/people/`, kết quả ở `vton/results/`.

## 6. Mô hình chạy ở đâu và được gọi thế nào

Backend không chạy mô hình. `vton_worker` gọi một app Gradio qua HTTP:

| `VTON_FASHN_URL` | Ý nghĩa |
|---|---|
| Mặc định: `https://fashn-ai-fashn-vton-1-5.hf.space` | Space công khai của FASHN trên Hugging Face |
| Địa chỉ máy của bạn | Máy có GPU (khoảng 8 GB VRAM) chạy cùng app đó |

**Ảnh của khách được gửi tới máy đó.** Với Space công khai, đó là máy chủ của Hugging Face.

Space công khai giới hạn thời gian GPU mỗi ngày ([ZeroGPU](https://huggingface.co/docs/hub/spaces-zerogpu)): 2 phút khi không đăng nhập, 5 phút với tài khoản miễn phí, 40 phút với PRO. Tức là chỉ vài ảnh một ngày cho **cả hệ thống** nếu không trả phí. Đặt `VTON_HF_TOKEN` để dùng hạn mức của tài khoản mình.

`FashnVtonEngine.run(person, garment, cloth_type, garment_photo_type)` làm lần lượt:

1. Đổi hai ảnh thành PNG RGB, xoay theo EXIF, nền trong suốt thành trắng, thu cạnh dài về tối đa 864 px (cỡ mô hình đọc).
2. `POST /gradio_api/upload` hai ảnh.
3. `POST /gradio_api/call/try_on`.
4. Đọc luồng sự kiện `GET /gradio_api/call/try_on/{event_id}` tới `complete` hoặc `error`.
5. Tải ảnh kết quả, đổi thành PNG. Chỉ tải từ đúng máy đã cấu hình (chống SSRF).

Tham số gửi đi:

| Tham số | Giá trị | Ghi chú |
|---|---|---|
| `category` | `upper` → `tops`, `lower` → `bottoms`, `overall` → `one-pieces` | |
| `garment_photo_type` | `flat-lay`; `model` nếu ảnh có loại `on_model` | Admin chọn "Worn by a model" khi tải ảnh có người đang mặc món đó |
| `num_timesteps` | 20 | Mức "nhanh" của FASHN |
| `guidance_scale` | 1,5 | |
| `seed` | 42 | |
| `segmentation_free` | `false` | Che áo cũ trước khi vẽ (xem mục 10) |

Khi FASHN trả HTTP 429 hoặc thông báo rõ đã hết hạn mức ZeroGPU, worker ghi `engine_rate_limited` và không tự gửi lại ảnh. Quá hạn HTTP hoặc hết thời gian xử lý thì ghi `engine_timeout`. Lỗi không có chi tiết như `event: error` kèm `data: null` thì ghi `engine_error`. Hai loại lỗi sau được thử lại trong giới hạn số lần cấu hình. Ảnh đầu vào hỏng hoặc loại đồ không hợp lệ thì ghi `invalid_input`.

## 7. API khách (`/api/v1/vton`)

| Method | Đường dẫn | Việc làm |
|---|---|---|
| GET | `/products/{id}/eligibility` | Sản phẩm có thử được không |
| GET | `/quota` | Số lượt còn lại, thời hạn lưu, tên máy xử lý `processor` và mã `processor_key` |
| POST | `/tasks` | Tạo tác vụ, trả 202 |
| GET | `/tasks`, `/tasks/{id}` | Lịch sử, trạng thái |
| GET | `/tasks/{id}/person`, `/tasks/{id}/result` | Tải ảnh (chỉ chủ sở hữu) |
| DELETE | `/tasks/{id}` | Xóa ảnh khách và ảnh kết quả. Đang `processing` thì bị từ chối (409) |

## 8. Điều kiện, hạn mức và cache

**Sản phẩm thử được khi:** tính năng bật, admin không tắt riêng sản phẩm, danh mục ánh xạ được sang loại đồ, loại đồ nằm trong `VTON_CLOTH_TYPES`, và có ảnh dùng được. Khách đang xem ảnh nào thì dùng ảnh đó, miễn là PNG, JPG hoặc WebP. Lời gọi API không nói rõ ảnh nào thì hệ thống tự chọn: `vton_garment` > `flat_lay` > `catalog`.

**Kiểm tra khi tạo tác vụ:** đồng ý xử lý ảnh, `processor_key` còn đúng (mục 9), biến thể hợp lệ, mỗi người một tác vụ đang chạy, 10 lượt trong 24 giờ, 10 lần gọi mỗi phút. Lượt tính cả lần thất bại và lần đã xóa ảnh. Ảnh khách tối đa 5 MB, cạnh ngắn ít nhất 256 px, dọc hoặc vuông.

**Gửi lại do mạng chập chờn:** trình duyệt kèm `Idempotency-Key`. Gửi lại cùng khóa và cùng ảnh thì nhận lại tác vụ cũ, không mất thêm lượt.

**Cache:** `CachedVtonEngine` tra theo SHA-256 của ảnh khách, ảnh đồ, loại đồ, tên engine `fashn-v1.5`, và loại ảnh đồ khi là `model`. Chỉ `scripts/prewarm_vton.py` được ghi vào cache, nên ảnh khách không bị giữ lại. Script này hữu ích khi hạn mức GPU ít: dựng sẵn kết quả rồi demo không cần gọi FASHN.

## 9. Cấu hình

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `VTON_ENABLED` | `true` | Bật tính năng |
| `VTON_FASHN_URL` | Space của FASHN | App chạy mô hình |
| `VTON_HF_TOKEN` | trống | Token Hugging Face (tùy chọn, không đưa vào git) |
| `VTON_CLOTH_TYPES` | `upper,lower,overall` | Loại đồ mở cho khách |
| `VTON_DAILY_QUOTA` | 10 | Lượt mỗi người mỗi 24 giờ |
| `VTON_RETENTION_HOURS` | 24 | Thời gian giữ ảnh |
| `VTON_MAX_ATTEMPTS` | 2 | Số lần vẽ tối đa của một tác vụ |
| `VTON_SERVICE_TIMEOUT_SECONDS` | 3600 | Thời gian chờ mô hình |
| `VTON_STALE_PROCESSING_MINUTES` | 75 | Ngưỡng coi là kẹt. Phải dài hơn thời gian chờ mô hình ít nhất 2 phút, nếu không backend không khởi động |
| `VTON_QUEUE_NAME` | `vton` | Tên hàng đợi |
| `VTON_RESULT_CACHE` | `true` | Đọc cache dựng sẵn |

Docker đọc `.env` ở thư mục gốc; API và worker chạy trên máy đọc `backend/.env`. API và `vton_worker` phải dùng cùng giá trị. Cách khởi động: [CHAY_DU_AN.md](CHAY_DU_AN.md).

**Sự đồng ý gắn với nơi nhận ảnh.** Hộp thoại hiện máy nhận và thời hạn lưu lấy từ `GET /quota`. Khách đồng ý thì trình duyệt gửi `consent=true` cùng `processor_key` tương ứng. Thiếu mã, hoặc máy nhận hay thời hạn lưu đã đổi, thì API trả HTTP 409 với `consent_required`; phải lấy lại thông tin và xin đồng ý lại. Worker cũng từ chối tác vụ cũ không có mã hoặc mã không còn đúng.

Khách xem được ảnh tới mốc sớm hơn trong hai mốc: hạn ghi khi tải lên, và hạn theo cấu hình hiện tại. Cam kết lưu và xóa chỉ áp dụng cho các bản sao do TrueLook giữ.

## 10. Đã thử và giới hạn

**Ảnh mẫu, Space công khai, không token, ngày 2026-12-14:**

| Ảnh | `segmentation_free` | Thời gian | Kết quả |
|---|---|---|---|
| Nữ + sơ mi nam (Oxford) | `true` | 29,8 giây | Áo ôm dáng nữ nhưng vạt áo chồng lấn vào quần |
| Cùng cặp ảnh | `false` | 45,0 giây | Sơ vin gọn, quần giữ nguyên |

Mặc định chọn `false` theo một cặp ảnh này; nên thử thêm nhiều ảnh trước khi dùng thật.

**Thời gian đi đâu** (Space công khai, đo ngày 2026-12-14):

| Phần | 30 bước | 10 bước |
|---|---|---|
| Gửi và tải ảnh | khoảng 5 giây | khoảng 5 giây |
| Chờ và sinh ảnh | 25,2 giây | 19,1 giây |
| Tổng | 30,6 giây | 24,5 giây |

Thời gian chờ phụ thuộc tải của Space. Hai phép đo trên chưa đủ để xác định độ trễ tối thiểu hoặc chi phí cố định của từng bước.

**Đo ngày 20/12/2026** với ba [cặp mẫu của FASHN](https://huggingface.co/spaces/fashn-ai/fashn-vton-1.5/tree/main/assets/examples), Space công khai, 20 bước, seed 42, `segmentation_free=false`, tắt cache và chỉ cho phép một lần xử lý mỗi mẫu. Chạy qua API, Redis, worker và MinIO trong Docker riêng. Cột toàn luồng đo từ lúc gửi ảnh tới khi tải xong kết quả, kiểm tra trạng thái cách nhau khoảng 0,8 giây. Giao diện thực tế hỏi mỗi 2 giây.

| Mẫu | API nhận | Worker | Toàn luồng | Nhận xét trên ảnh 576 × 822 px |
|---|---:|---:|---:|---|
| Áo xanh, mẫu 3 | 0,87 s | 18,83 s | 20,68 s | Sai tay áo, mất họa tiết và thay đổi cả quần jean. |
| Chân váy trắng, mẫu 5 | 0,21 s | 10,18 s | 10,80 s | Dáng tầng khá sát, họa tiết nhỏ khó thấy. |
| Váy đỏ, mẫu 1 | 0,32 s | 26,31 s | 27,16 s | Giữ được màu, đường nhún, tay phồng và gấu váy. |

Trung bình của ba lượt thành công trong đợt đầu là 19,55 giây. Khoảng sáu giờ sau, hai lượt thử áo xanh ở 50 bước hoặc không che áo cũ đều nhận lỗi không nêu nguyên nhân từ Space. Kiểm tra lại với cấu hình ban đầu trên bản mới cũng nhận `engine_error` sau 4,30 giây. Space vẫn báo `RUNNING` và trả thông tin API. Do chưa xác định được nguyên nhân lỗi tạo ảnh, hệ thống vẫn dùng 20 bước. Khung xem trước và khung kết quả nay hiển thị trọn ảnh dọc để không làm mất chi tiết ở đầu hoặc chân.

**"Tự fit kiểu áo":** mô hình vẽ áo theo dáng người trong ảnh, nên áo sơ mi nam mặc lên nữ được bó eo, thu vai. Không có nút điều khiển độ rộng hay kiểu cắt, và đây không phải gợi ý size thật.

**Giới hạn:**

- Ảnh ra tối đa 576×864.
- Space công khai không có cam kết hoạt động và hạn mức rất ít.
- Cả shop chỉ vẽ một ảnh mỗi lúc, nhiều khách cùng thử thì phải chờ nhau. Một lần gọi FASHN bị treo giữ chỗ tới 1 giờ (`VTON_SERVICE_TIMEOUT_SECONDS`).
- Ảnh khách rời khỏi hệ thống. Câu xin đồng ý có ghi tên máy nhận ảnh, nhưng TrueLook không xóa được bản sao ở máy đó.
- Bộ phân vùng cơ thể mà FASHN v1.5 dùng theo [giấy phép NVIDIA SegFormer](https://github.com/NVlabs/SegFormer/blob/master/LICENSE) (chỉ nghiên cứu, đánh giá). Kiểm tra trước khi dùng thương mại.

## 11. Mã nguồn

| Đường dẫn (trong `backend/app/`) | Nội dung |
|---|---|
| `features/vton/router.py`, `schemas.py` | API cho khách |
| `features/vton/service.py` | Điều kiện, hạn mức, tạo và xóa tác vụ |
| `features/vton/mapping.py` | Danh mục → loại đồ, chọn ảnh đồ |
| `features/vton/model.py` | Bảng `vton_tasks` |
| `vton_worker.py` | Khởi động `vton_worker`, hàng đợi và lịch của nó |
| `jobs/vton.py` | Việc của `vton_worker`: vẽ, thử lại, cứu tác vụ kẹt, xóa ảnh |
| `integrations/vton_engine.py` | `FashnVtonEngine` (lời gọi mô hình) và cache |
| `worker.py` | Khởi động `arq_worker` (email, đơn hàng) |

Ngoài ra: `backend/scripts/prewarm_vton.py`, `frontend/components/store/try-on-modal.tsx`, `frontend/lib/vton.ts`.

## 12. Kiểm thử

```powershell
cd backend
.venv\Scripts\python.exe -m pytest tests/test_vton.py tests/test_vton_adversarial.py tests/test_vton_fashn.py tests/test_rules_vton_images.py -q
```

Test không gọi mô hình thật và không đụng tới Redis của shop: `tests/conftest.py` trỏ `VTON_FASHN_URL` tới địa chỉ giả và `REDIS_URL` về bộ nhớ. Cách chạy cả bộ test: [PERMISSIONS.md](agent-review/PERMISSIONS.md).
