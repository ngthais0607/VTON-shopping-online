# VTON 2D phía backend: code đi qua đâu, gọi API ở đâu, mỗi đoạn xử lý gì

Tài liệu này chỉ nói về **backend** (`backend/app/`). Luồng chạy nhìn từ ngoài, vai trò từng worker, cấu hình và giới hạn xem [VTON_2D.md](VTON_2D.md). Cách mô hình thay áo xem [FASHN_VTON_1_5.md](FASHN_VTON_1_5.md).

Số dòng lấy trên nhánh `feat/vton-fashn-open` ngày 2026-12-23. Code đổi thì số dòng sẽ lệch, tên hàm vẫn tìm được. Các đoạn code được rút gọn: `...` là phần lược bớt, vài dòng được gộp lại cho ngắn.

## 1. Bản đồ thư mục

```
backend/app/
├── main.py                     Gắn router, chuẩn bị MinIO và hàng đợi
├── core/config.py              Các biến VTON_*
├── features/vton/              NGHIỆP VỤ
│   ├── router.py               Địa chỉ API /api/v1/vton/...
│   ├── service.py              Kiểm tra điều kiện, tạo, đọc, xóa tác vụ
│   ├── mapping.py              Danh mục → loại đồ, chọn ảnh áo
│   ├── schemas.py              Dạng JSON trả về
│   └── model.py                Bảng vton_tasks
├── integrations/               NÓI CHUYỆN VỚI HỆ THỐNG KHÁC
│   ├── queue.py                Redis
│   ├── storage.py              MinIO
│   └── vton_engine.py          Mô hình FASHN (gọi API ra ngoài)
├── vton_worker.py              Khởi động worker thử đồ và lịch định kỳ
└── jobs/vton.py                Xử lý một tác vụ, thử lại, cứu tác vụ kẹt, dọn ảnh
```

Chiều phụ thuộc:

```
router.py ──► service.py ──► mapping.py, model.py, integrations/queue.py, integrations/storage.py
vton_worker.py ──► jobs/vton.py ──► service.py, integrations/vton_engine.py, integrations/storage.py
```

`router.py` không chứa luật. `service.py` và `jobs/vton.py` không biết FASHN được gọi bằng HTTP ra sao. `vton_engine.py` không biết gì về sản phẩm hay người dùng.

## 2. Một yêu cầu đi từ thư mục này sang thư mục kia

```
POST /api/v1/vton/tasks
  │
  ▼  TIẾN TRÌNH 1: API (FastAPI)
features/vton/router.py         create_task          nhận request, xác thực
  ▼
features/vton/service.py        create_task          kiểm tra, làm sạch ảnh
  ├─► features/vton/mapping.py                       loại đồ, ảnh áo
  ├─► integrations/storage.py   put                  lưu ảnh khách
  ├─► features/vton/model.py    VtonTask             ghi dòng "queued"
  └─► integrations/queue.py     enqueue              đẩy ID vào Redis
  │
  └─► trả HTTP 202 ngay, chưa có ảnh

  ▼  TIẾN TRÌNH 2: vton_worker (ARQ)
vton_worker.py                  process_vton_task    nhận ID từ Redis
  ▼
jobs/vton.py                    process_vton_task    giành tác vụ
  ├─► integrations/storage.py   get                  đọc ảnh người, ảnh áo
  ├─► integrations/vton_engine.py  run               GỌI FASHN (4 lời gọi HTTP)
  └─► integrations/storage.py   put                  lưu ảnh kết quả, đổi sang "succeeded"
```

Hai tiến trình không gọi hàm của nhau. Chúng chỉ liên lạc qua **Redis** (ID tác vụ), **database** (trạng thái) và **MinIO** (ảnh).

## 3. Gọi API ở đâu

### 3.1. API mà backend **mở ra** cho bên ngoài gọi vào

Khai trong [router.py](../backend/app/features/vton/router.py#L30), tiền tố `/api/v1/vton`, gắn vào app ở [main.py](../backend/app/main.py#L107).

| Method, đường dẫn | Dòng | Đăng nhập | Hàm ở service | Xử lý gì |
|---|---|---|---|---|
| `GET /products/{id}/eligibility` | 37 | Không bắt buộc | `get_eligibility` | Sản phẩm thử được không |
| `GET /quota` | 54 | Có | `get_quota` | Số lượt còn lại, máy nhận ảnh, thời hạn lưu |
| `POST /tasks` | 63 | Có | `create_task` | Tạo tác vụ, trả 202 |
| `GET /tasks` | 107 | Có | `list_tasks` | Lịch sử |
| `GET /tasks/{id}` | 119 | Có | `get_task` | Trạng thái |
| `GET /tasks/{id}/person` | 129 | Có | `read_task_image` | Tải ảnh khách đã gửi |
| `GET /tasks/{id}/result` | 146 | Có | `read_task_image` | Tải ảnh kết quả |
| `DELETE /tasks/{id}` | 163 | Có | `delete_task_images` | Xóa ảnh khách và kết quả |

### 3.2. API mà backend **gọi ra ngoài**

| Gọi tới | Nơi gọi | Để làm gì |
|---|---|---|
| **App FASHN** (HTTP) | [vton_engine.py](../backend/app/integrations/vton_engine.py#L107) | Sinh ảnh thử đồ |
| MinIO | [storage.py](../backend/app/integrations/storage.py#L62) | Lưu, đọc, xóa ảnh |
| Redis | [queue.py](../backend/app/integrations/queue.py#L30) | Xếp hàng tác vụ |

Lời gọi tới mô hình chỉ có **một chỗ duy nhất**, là `vton_engine.py`. Chỉ `vton_worker` và script dựng sẵn ảnh demo ([prewarm_vton.py](../backend/scripts/prewarm_vton.py)) dùng nó. API không bao giờ gọi mô hình.

## 4. Giải thích code theo thứ tự chạy

### 4.1. Khởi tạo: `main.py`

Ở đâu: [main.py](../backend/app/main.py#L71), dòng 71–72 và 107.

```python
application.state.product_storage = MinioProductStorage(application_settings)
application.state.task_queue = create_task_queue(application_settings.redis_url)
...
application.include_router(vton_router)
```

**Xử lý gì:** chuẩn bị sẵn MinIO và hàng đợi một lần khi app khởi động, rồi bật các đường dẫn `/api/v1/vton`. Kết nối Redis chỉ mở khi gửi việc đầu tiên (mục 4.7).

### 4.2. Nhận request: `router.py`

Ở đâu: [router.py](../backend/app/features/vton/router.py#L63), dòng 63–104.

```python
@router.post("/tasks", response_model=VtonTaskResponse, status_code=status.HTTP_202_ACCEPTED)
@limiter.limit("10/minute")
async def create_task(
    request: Request,
    person_image: UploadFile = File(...),
    product_id: int = Form(...),
    variant_id: int | None = Form(default=None),
    image_id: str | None = Form(default=None, max_length=100),
    consent: bool = Form(default=False),
    processor_key: str | None = Form(default=None, max_length=64),
    idempotency_key: str | None = Header(default=None, max_length=64),
    db: Session = Depends(get_db),
    storage: ProductStorage = Depends(get_product_storage),
    queue: TaskQueue = Depends(get_task_queue),
    settings: Settings = Depends(get_app_settings),
    current_user: User = Depends(get_current_user),
):
    return await service.create_task(db, storage, queue, settings, current_user, ...)
```

**Xử lý gì:**

- `@limiter.limit` chặn gọi quá 10 lần mỗi phút.
- `Form`, `File`, `Header` đọc dữ liệu multipart.
- `processor_key` là mã của máy nhận ảnh mà khách vừa đồng ý, lấy từ `GET /quota`.
- `Depends(get_current_user)` bắt buộc đăng nhập.
- `Depends` còn lại bơm database, MinIO, hàng đợi vào, nên test thay được bằng bản giả.
- Cuối cùng giao hết cho `service`.

### 4.3. Điều kiện thử đồ: `service.py` và `mapping.py`

Ở đâu: `_eligibility_for`, [service.py](../backend/app/features/vton/service.py#L79).

```python
product = product_service.get_product(db, product_id, is_admin=is_admin)
if product.vton_enabled is False:
    return product, None, None, "disabled_by_admin"
cloth_type = cloth_type_for_category(product.category)
name = (product.name or "").lower()
if cloth_type == "overall" and "skirt" in name and "dress" not in name:
    cloth_type = "lower"
if cloth_type is None:
    return product, None, None, "category_unsupported"
enabled = {part.strip() for part in settings.vton_cloth_types.split(",")}
if cloth_type not in enabled:
    return product, cloth_type, None, "cloth_type_disabled"
if image_id is not None:
    garment = pick_image_by_id(product.images, image_id)
else:
    garment = pick_garment_image(product.images, color)
if garment is None:
    return product, cloth_type, None, "garment_image_missing"
```

**Xử lý gì:** quyết định sản phẩm có thử được không, loại đồ gì, dùng ảnh nào. Sản phẩm thuộc nhóm "váy đầm" mà tên có "skirt" và không có "dress" thì tính là đồ mặc dưới.

Sản phẩm đang ẩn (chưa bật hoặc chưa có biến thể nào bật) thì khách nhận 404. Admin vẫn nhận được các lý do ở trên để chuẩn bị ảnh cho bản nháp; khi không còn thiếu gì, `get_eligibility` (dòng 109) trả `product_hidden`. Tạo tác vụ thì admin cũng theo luật của khách.

Các hàm trong [mapping.py](../backend/app/features/vton/mapping.py):

| Hàm, dòng | Xử lý gì |
|---|---|
| `CATEGORY_CLOTH_TYPES`, 12 | 3 nhóm đồ: áo (`tops`, `outerwear`) → `upper`, quần (`bottoms`) → `lower`, váy đầm (`dresses-skirts`) → `overall` |
| `garment_photo_type`, 23 | Ảnh loại `on_model` → `model`, còn lại → `flat-lay` |
| `cloth_type_for_category`, 32 | Tra bảng theo danh mục, không có thì theo danh mục cha; danh mục khác không thử được |
| `pick_garment_image`, 44 | Chấm điểm: đúng màu > không gắn màu; `vton_garment` > `flat_lay` > `catalog`; thứ tự nhỏ hơn |
| `pick_image_by_id`, 72 | Lấy đúng ảnh khách chọn, bỏ file SVG |

### 4.4. Tạo tác vụ: `service.create_task`

Ở đâu: [service.py](../backend/app/features/vton/service.py#L242), dòng 242–462. Bốn phần chạy lần lượt.

**Phần 1, chặn sớm** (dòng 259–340). Chưa lưu gì:

```python
_require_enabled(settings)                  # tính năng đang bật
if not consent: raise BusinessRuleError(..., code="consent_required")
if idempotency_key:                         # gửi lại: trả tác vụ cũ
    existing = _find_by_idempotency_key(db, user, idempotency_key)
    if existing is not None:
        return await replay(existing)
...                                         # variant_id phải thuộc đúng product_id và đang bán
...                                         # _eligibility_for (mục 4.3)
if processor_key != processor_fingerprint(settings):
    raise ConflictError(..., code="consent_required")    # máy nhận ảnh đã khác lúc khách đồng ý
```

`replay` (dòng 265) chỉ trả tác vụ cũ khi cùng sản phẩm, cùng biến thể, cùng ảnh. Khác đi thì báo `idempotency_key_conflict`.

**Phần 2, làm sạch và lưu ảnh** (dòng 342–361):

```python
person_bytes = await asyncio.to_thread(_prepare_person_photo, stream, filename, content_type)
task_id = str(uuid4())
person_object = f"vton/people/{task_id}.jpg"
try:
    async with asyncio.timeout(UPLOAD_TIMEOUT_SECONDS):          # 10 giây
        await asyncio.to_thread(storage.put, person_object, BytesIO(person_bytes), "image/jpeg")
except Exception as error:                                       # MinIO hỏng: báo khách ngay
    raise ServiceUnavailableError(..., code="vton_storage_unavailable") from error
```

**Phần 3, giới hạn theo người dùng rồi ghi dòng** (`save_submission`, dòng 363–422):

```python
db.rollback()                                                    # bỏ bản đọc cũ, xem ghi chú dưới
db.query(User.id).filter(User.id == owner_id).with_for_update().one()    # khóa dòng user
...                                                              # request trùng vừa ghi xong: trả tác vụ đó
db.execute(update(VtonTask)...values(status="failed", error_code="engine_timeout", ...))   # bỏ tác vụ treo quá lâu
if _has_active_task(db, user): raise ConflictError(..., code="vton_task_in_progress")
if get_quota(db, settings, user).remaining <= 0: raise TooManyRequestsError(..., code="vton_quota_exceeded")

task = VtonTask(id=task_id, status="queued", person_object=person_object,
                garment_object=garment_object, consent_at=now, processor_key=processor_key,
                expires_at=now + timedelta(hours=settings.vton_retention_hours), ...)
db.add(task); db.commit()
```

**Phần 4, dọn và xếp hàng** (dòng 424–462):

```python
try:
    task = await run_in_threadpool(save_submission)
except Exception:                            # bị từ chối: xóa ảnh vừa lưu
    db.rollback()
    await _delete_quietly(storage, person_object)
    raise
...
try:
    async with asyncio.timeout(ENQUEUE_TIMEOUT_SECONDS):         # 2 giây
        await queue.enqueue(TASK_JOB_NAME, task.id,
                            queue_name=settings.vton_queue_name, job_id=task.id)
except Exception:                            # Redis lỗi: cron sẽ gửi lại
    logger.exception(...)
return task
```

**Vì sao xếp như vậy:**

- Khóa dòng người dùng để hai request cùng lúc không cùng lọt qua kiểm tra. Mỗi người một tác vụ đang chạy, tối đa 10 lượt trong 24 giờ.
- `db.rollback()` trước khi khóa: MariaDB cho một giao dịch đọc mãi bản dữ liệu của lần đọc đầu tiên. Không bỏ nó đi thì khóa xong vẫn không thấy tác vụ mà request kia vừa ghi.
- Ảnh lưu **trước** khi khóa: MinIO chậm thì các request khác của khách đó không phải chờ theo.
- Database ghi **trước**, Redis gửi **sau**. Redis lỗi thì tác vụ vẫn còn, cron gửi lại.
- Chỉ gửi **ID** vào Redis, không gửi ảnh.
- `asyncio.to_thread` và `run_in_threadpool` chạy lệnh MinIO và database (đồng bộ) ở luồng phụ để không chặn server.

### 4.5. Làm sạch ảnh khách: `_prepare_person_photo`

Ở đâu: [service.py](../backend/app/features/vton/service.py#L183), dòng 183–219.

```python
payload = stream.read(MAX_PERSON_BYTES + 1)              # đọc tối đa 5 MB + 1 byte
...
sniffed = product_images.sniff_image_type(payload[:16])  # xem nội dung thật, không tin đuôi file
...
product_images.validate_image_content(payload, label="Photo")
with Image.open(BytesIO(payload)) as raw:
    oriented = ImageOps.exif_transpose(raw).convert("RGB")   # xoay đúng chiều
width, height = oriented.size
if min(width, height) < MIN_PERSON_SIDE: ...             # cạnh ngắn ≥ 256
if height < width: ...                                   # phải là ảnh dọc hoặc vuông
oriented.save(out, format="JPEG", quality=92)            # mã hóa lại, mất EXIF và GPS
```

**Xử lý gì:** chặn file giả, file quá lớn, ảnh sai khổ, và xóa thông tin vị trí trước khi lưu.

### 4.6. Bảng dữ liệu: `model.py`

Ở đâu: [model.py](../backend/app/features/vton/model.py#L24).

| Cột | Ý nghĩa |
|---|---|
| `id` | UUID của tác vụ |
| `user_id`, `product_id`, `variant_id` | Ai thử món nào |
| `cloth_type` | `upper`, `lower`, `overall` |
| `engine` | Tên mô hình, hiện luôn là `fashn-v1.5` |
| `status` | `queued`, `processing`, `succeeded`, `failed`; database từ chối giá trị khác |
| `attempts`, `error_code` | Số lần đã vẽ, mã lỗi cuối |
| `idempotency_key` | Khóa trình duyệt gửi kèm để nhận ra lần gửi lại |
| `processor_key`, `expires_at` | Khách đồng ý với máy nhận ảnh nào, ảnh được giữ tới lúc nào |
| `person_object`, `garment_object`, `result_object` | **Tên file** trên MinIO, không chứa ảnh |
| `consent_at`, `created_at`, `started_at`, `finished_at`, `purged_at` | Mốc thời gian (UTC). Có `purged_at` nghĩa là ảnh đã xóa |

Luật "mỗi người một tác vụ đang chạy" được database ép luôn (dòng 39): SQLite dùng unique index có điều kiện; MariaDB dùng cột sinh `active_user_id`, tạo trong [migration](../backend/alembic/versions/d2e3f4a5b6c7_vton_one_active_task_per_user.py).

### 4.7. Đẩy vào hàng đợi: `queue.py`

Ở đâu: [queue.py](../backend/app/integrations/queue.py#L30).

```python
if self._pool is None:                                   # kết nối Redis lần đầu mới mở
    self._pool = await create_pool(parse_redis_settings(self._redis_url))
...
job = await self._pool.enqueue_job(task_name, *args, **options)
```

**Xử lý gì:** gửi việc tên `process_vton_task` vào hàng `vton`. `job_id` bằng ID tác vụ nên gửi hai lần vẫn chỉ có một việc.

### 4.8. Tiến trình worker: `vton_worker.py`

Ở đâu: [vton_worker.py](../backend/app/vton_worker.py#L22). Docker Compose tự chạy nó trong container `vton_worker`. Không dùng Docker thì mở một cửa sổ riêng:

```powershell
cd backend
.venv\Scripts\python.exe -m arq app.vton_worker.WorkerSettings
```

```python
async def startup(ctx):
    settings = get_settings()
    ...
    ctx["storage"] = MinioProductStorage(settings)
    engine = create_vton_engine(settings)
    if settings.vton_result_cache:
        engine = CachedVtonEngine(engine, ctx["storage"])    # bọc cache
    ctx["engine"] = engine

class WorkerSettings:                                        # dòng 89
    functions = [process_vton_task]
    cron_jobs = [cron_skipping_missed(cron_recover_vton_tasks, second={0, 30}),
                 cron_skipping_missed(cron_purge_vton_data, minute={7})]
    queue_name = get_settings().vton_queue_name              # "vton"
    max_jobs = 1        # một ảnh mỗi lúc
    max_tries = 5       # cho ARQ chạy lại việc bị cắt ngang khi worker dừng
    keep_result = 0     # để gửi lại được cùng job_id
    job_timeout = get_settings().vton_service_timeout_seconds + 60    # 61 phút
```

**Xử lý gì:** nhận ID từ Redis, mở phiên database, gọi `jobs/vton.py`. Không bật tiến trình này thì tác vụ nằm chờ ở `queued`.

`cron_skipping_missed` (trong `queue.py`) là `cron` của ARQ, thêm một điểm: máy ngủ rồi thức dậy thì mỗi việc theo lịch chỉ chạy một lần, không chạy bù từng lượt đã lỡ. `arq_worker` cũng dùng hàm này.

`max_tries` không phải số lần vẽ. Số lần vẽ đếm ở cột `attempts` và bị chặn bởi `VTON_MAX_ATTEMPTS` (mặc định 2).

### 4.9. Xử lý một tác vụ: `jobs/vton.py`

Ở đâu: `process_vton_task`, [jobs/vton.py](../backend/app/jobs/vton.py#L143), dòng 143–313.

**Giành tác vụ** (`_claim`, dòng 114):

```python
_retire_unsafe_requests(db, settings, task_id)   # quá hạn, đổi máy nhận ảnh, tính năng tắt: failed
result = db.execute(
    update(VtonTask)
    .where(VtonTask.id == task_id, VtonTask.status == "queued", VtonTask.purged_at.is_(None))
    .values(status="processing", started_at=..., attempts=VtonTask.attempts + 1, ...)
)
if result.rowcount != 1:
    return None          # việc trùng, đã hủy hoặc vừa bị loại ở trên: bỏ qua
```

**Phòng khi worker bị dừng** (`process_vton_task`, dòng 155–170):

```python
try:
    return await _run_claimed(db, storage, engine, settings, task)
except asyncio.CancelledError:                   # docker compose stop, restart, up --build
    _retry_or_fail(db, task_id, "worker_stopped", retryable=True, ...)    # trả tác vụ về queued
    raise                                        # ARQ giữ việc này, chạy lại khi worker bật lên
```

**Gom đầu vào, gọi mô hình** (`_run_claimed`, dòng 173):

```python
photo_type = garment_photo_type(db.query(ProductImage.kind)...)     # flat-lay hay model
person  = await asyncio.to_thread(storage.get, person_object)
garment = await asyncio.to_thread(storage.get, garment_object)
remaining = (deadline - service.utcnow()).total_seconds()           # còn bao lâu tới hạn xóa ảnh
...
try:
    async with asyncio.timeout(remaining):
        output = await engine.run(person, garment, cloth_type, photo_type)   # ◄ GỌI MÔ HÌNH
except VtonEngineError as error:
    return _retry_or_fail(db, task_id, error.code, retryable=error.retryable, ...)
```

**Lưu kết quả** (dòng 254–269, rồi `_save_result`, dòng 272):

```python
with Image.open(BytesIO(output)) as probe:
    probe.verify()                                    # ảnh phải đọc được
result_object = f"vton/results/{task_id}-{attempts}.png"     # mỗi lần vẽ một tên riêng
await asyncio.to_thread(storage.put, result_object, BytesIO(output), "image/png")
done = _transition(db, task_id, attempts, status="succeeded", result_object=result_object, ...)
if not done:                                          # đã hết hạn hoặc được giao vẽ lại
    await service._delete_quietly(storage, result_object)
```

Ảnh đã vẽ xong thì được lưu nốt dù worker đang dừng (`asyncio.shield`, dòng 265): vẽ lại tốn thêm một lượt GPU.

`_transition` (dòng 29) chỉ cập nhật khi tác vụ còn `processing`, đúng lần vẽ này và chưa bị xóa. Nhờ vậy một worker trả lời muộn không đè lên kết quả của lần vẽ sau, cũng không làm "sống lại" tác vụ đã hết hạn.

**Thử lại hoạt động thế nào** (`_retry_or_fail`, dòng 57): lỗi tạm thời và mới vẽ dưới 2 lần thì chỉ đổi trạng thái về `queued`. Hàm này **không** gửi lại vào Redis; cron khôi phục (mỗi 30 giây) làm việc đó. Riêng khi worker bị dừng, việc vẫn nằm trong Redis nên chạy lại ngay khi worker bật lên.

### 4.10. Gọi mô hình: `vton_engine.py`

Ở đâu: [vton_engine.py](../backend/app/integrations/vton_engine.py#L56). Máy chạy mô hình là `VTON_FASHN_URL` ([config.py](../backend/app/core/config.py#L71)), mặc định `https://fashn-ai-fashn-vton-1-5.hf.space`.

**Chuẩn bị** (`run`, dòng 72):

```python
category = _CATEGORIES.get(cloth_type)        # upper→tops, lower→bottoms, overall→one-pieces
images = [await asyncio.to_thread(_as_png, person),
          await asyncio.to_thread(_as_png, garment)]
async with asyncio.timeout(self._timeout):    # tổng thời gian chờ tối đa
    output = await self._generate(images, category, garment_photo_type)
return await asyncio.to_thread(_as_png, output)
```

`_as_png` (dòng 199) xoay ảnh theo EXIF, đổi nền trong suốt thành trắng, thu cạnh dài về tối đa 864 px.

**Bốn lời gọi HTTP** (`_generate`, dòng 107):

```python
# 1. Gửi hai ảnh lên, nhận 2 đường dẫn tạm
upload = await client.post("/gradio_api/upload", files=[("files", ("person.png", ...)),
                                                        ("files", ("garment.png", ...))])
person_path, garment_path = upload.json()

# 2. Ra lệnh sinh ảnh, nhận event_id
call = await client.post("/gradio_api/call/try_on", json={"data": [
    _file_data(person_path), _file_data(garment_path),
    category,               # tops / bottoms / one-pieces
    garment_photo_type,     # flat-lay / model
    _TIMESTEPS,             # 20   số bước khử nhiễu
    _GUIDANCE,              # 1.5  mức bám theo ảnh áo
    _SEED,                  # 42   cùng đầu vào ra cùng kết quả
    _SEGMENTATION_FREE,     # False = che áo cũ trước khi vẽ
]})

# 3. Chờ: đọc luồng sự kiện GET /gradio_api/call/try_on/{event_id}
result = await self._wait(client, call.json()["event_id"])

# 4. Tải ảnh kết quả
download = await client.get(self._result_url(result))
```

`_wait` (dòng 146) đọc từng dòng của luồng sự kiện:

```python
async for line in stream.aiter_lines():
    if line.startswith("event:"): event = line[len("event:"):].strip()
    elif line.startswith("data:"):
        if event == "complete": return json.loads(line[len("data:"):])[0]
        if event == "error":
            if ...: raise _rate_limited()     # FASHN nói rõ đã hết hạn mức GPU: không gửi lại
            raise _failed("FASHN could not generate the picture")
```

HTTP 429 cũng tính là hết hạn mức (dòng 95).

**Hai lớp bảo vệ:**

- `_result_url` (dòng 172) chỉ tải từ đúng máy đã cấu hình, không đi theo link sang máy lạ (chống SSRF).
- `VTON_HF_TOKEN` gửi qua header `x-hf-authorization` (dòng 68), không bao giờ ra tới trình duyệt.

**Cache** (`CachedVtonEngine`, dòng 231): tính SHA-256 của ảnh người, ảnh áo, loại đồ, tên engine (và loại ảnh áo khi là `model`), có sẵn thì trả luôn. Chỉ [prewarm_vton.py](../backend/scripts/prewarm_vton.py) được ghi, nên ảnh khách không bị lưu vào cache.

### 4.11. Đọc và xóa kết quả

Ở đâu: [service.py](../backend/app/features/vton/service.py#L492).

| Hàm, dòng | Xử lý gì |
|---|---|
| `get_task`, 492 | Lọc theo cả ID và `user_id`, nên không xem được của người khác. Quá hạn lưu thì trả 404, dù file chưa kịp xóa |
| `list_tasks`, 499 | Lịch sử còn hạn, mới nhất trước |
| `read_task_image`, 517 | Đọc ảnh từ MinIO |
| `delete_task_images`, 536 | Từ chối nếu đang `processing`, ngược lại xóa ngay |
| `purge_task`, 553 | Xóa file trên MinIO xong mới xóa tên file trong database |

Ảnh trả về kèm `Cache-Control: private, no-store`. MinIO chỉ mở công khai thư mục `products/*` ([storage.py](../backend/app/integrations/storage.py#L56)), nên ảnh trong `vton/` không có link công khai.

[schemas.py](../backend/app/features/vton/schemas.py#L23) ẩn tên file MinIO khỏi JSON, chỉ trả `has_result` và `has_person_image`.

### 4.12. Việc theo lịch

| Hàm | Lịch | Xử lý gì |
|---|---|---|
| `recover_vton_tasks`, [dòng 316](../backend/app/jobs/vton.py#L316) | 30 giây | `processing` quá 75 phút: xếp lại hoặc `failed`. `queued` không còn được phép gửi ảnh đi: `failed`. `queued` cũ hơn 30 giây: gửi lại vào Redis |
| `purge_expired_vton_data`, [dòng 354](../backend/app/jobs/vton.py#L354) | 1 giờ | Xóa ảnh của tác vụ quá 24 giờ, tối đa 200 tác vụ mỗi lượt. Xóa cả file cũ hơn 24 giờ trong `vton/people/` và `vton/results/` mà không còn dòng nào trỏ tới |

## 5. Vòng đời trạng thái

```
          create_task            _claim                 lưu kết quả xong
  (chưa có) ──────► queued ──────────────► processing ──────────────► succeeded
                      ▲                        │
                      ├──── lỗi tạm thời ──────┤
                      └──── worker bị dừng ────┤
                                               └─ hết lượt vẽ, lỗi vĩnh viễn ─► failed
```

`queued` cũng chuyển thẳng sang `failed` khi khách xóa ảnh, khi quá hạn lưu, khi máy nhận ảnh đã khác lúc khách đồng ý, khi tính năng bị tắt, hoặc khi đã treo quá 75 phút mà khách gửi ảnh mới.

## 6. Mã lỗi

### 6.1. Khi worker chạy

Ghi ở cột `error_code`. "Có" nghĩa là được vẽ lại, tổng cộng tối đa `VTON_MAX_ATTEMPTS` lần.

| Mã | Khi nào | Thử lại |
|---|---|---|
| `engine_error` | Lỗi mạng, HTTP, FASHN báo lỗi hoặc trả ảnh hỏng, không lưu được kết quả vào MinIO | Có |
| `engine_timeout` | Quá `VTON_SERVICE_TIMEOUT_SECONDS`, hoặc treo quá 75 phút | Có |
| `engine_rate_limited` | HTTP 429, hoặc FASHN nói rõ đã hết hạn mức GPU | Không |
| `worker_stopped` | Worker bị dừng giữa lúc vẽ | Có |
| `internal_error` | Lỗi không lường trước, ảnh kết quả không mở được | Lỗi lạ thì có, ảnh hỏng thì không |
| `invalid_input` | Ảnh không giải mã được, loại đồ lạ | Không |
| `person_image_missing` | Ảnh khách không còn trên MinIO | Không |
| `garment_unavailable` | Ảnh áo không còn trên MinIO | Không |
| `expired` | Quá hạn lưu trong lúc chờ hoặc đang vẽ | Không |
| `consent_required` | Máy nhận ảnh hoặc thời hạn lưu đã khác lúc khách đồng ý | Không |
| `vton_disabled` | Tính năng bị tắt khi tác vụ còn chờ | Không |
| `cancelled` | Khách xóa ảnh khi tác vụ còn chờ | Không |

Trong `jobs/vton.py` còn một nhánh chờ riêng cho mã `engine_unavailable`, nhưng `FashnVtonEngine` hiện không phát mã này nên nhánh đó không chạy.

### 6.2. Khi khách gửi ảnh (`POST /tasks`)

Không có tác vụ nào được tạo và không mất lượt.

| Mã | HTTP | Khi nào |
|---|---|---|
| `consent_required` | 400, 409 | Chưa đồng ý (400), hoặc đồng ý với thông tin đã cũ (409) |
| `product_not_found`, `variant_not_found` | 404 | Sản phẩm không có hoặc đang ẩn; biến thể không thuộc sản phẩm này hoặc đã ngừng bán |
| `vton_unsupported_product` | 400 | Sản phẩm không thử được, lý do ở `details.reason` |
| `invalid_person_image`, `invalid_product_image` | 400 | Không phải ảnh PNG, JPG, WebP, hoặc file hỏng |
| `image_too_large`, `image_dimensions_exceeded` | 400 | Quá 5 MB, quá 8192 px một cạnh hoặc quá 16 megapixel |
| `person_image_too_small`, `person_image_not_portrait` | 400 | Cạnh ngắn dưới 256 px, hoặc ảnh nằm ngang |
| `vton_storage_unavailable` | 503 | MinIO không nhận ảnh trong 10 giây |
| `vton_task_in_progress` | 409 | Khách còn tác vụ đang chạy |
| `vton_quota_exceeded` | 429 | Hết 10 lượt trong 24 giờ |
| `idempotency_key_conflict` | 409 | Cùng `Idempotency-Key` nhưng khác yêu cầu, hoặc tác vụ cũ đã xóa ảnh |
| `vton_replay_unavailable` | 503 | Gửi lại nhưng không đọc được ảnh cũ để đối chiếu |
| `vton_disabled` | 503 | Tính năng đang tắt |

### 6.3. Khi khách xem hoặc xóa ảnh

| Mã | HTTP | Khi nào |
|---|---|---|
| `vton_task_not_found` | 404 | Không có tác vụ đó, của người khác, đã xóa hoặc quá hạn lưu |
| `vton_image_not_found` | 404 | Chưa có ảnh, hoặc MinIO không đọc được |
| `vton_task_in_progress` | 409 | Đang vẽ nên chưa xóa được |
| `vton_erase_failed` | 503 | MinIO không xóa được, ảnh vẫn được ghi nhớ để xóa lại |

## 7. Muốn sửa gì thì mở file nào

| Muốn | Mở |
|---|---|
| Đổi máy chạy mô hình | Biến `VTON_FASHN_URL` trong `.env` ở thư mục gốc (Docker) hoặc `backend/.env` (chạy trên máy), không sửa code |
| Đổi số bước, guidance, seed | `integrations/vton_engine.py`, dòng 24–32 |
| Thêm danh mục được thử đồ | `features/vton/mapping.py`, dòng 12–17 |
| Đổi hạn mức, thời gian giữ ảnh, số lần vẽ | Biến môi trường; giá trị mặc định ở `core/config.py`, dòng 69–86 |
| Đổi lịch chạy hoặc số ảnh vẽ cùng lúc | `vton_worker.py`, `WorkerSettings` (dòng 89) |
| Thêm điều kiện kiểm tra ảnh | `features/vton/service.py`, `_prepare_person_photo` |
| Thêm đường dẫn API | `features/vton/router.py`, viết hàm xử lý trong `service.py` |
| Thay mô hình khác | Viết lớp mới theo `VtonEngine` (dòng 42), sửa `create_vton_engine` (dòng 267), đều trong `integrations/vton_engine.py` |

## 8. Test của phần này

| File trong `backend/tests/` | Kiểm tra |
|---|---|
| `test_vton_fashn.py` | Lời gọi FASHN với máy giả: tham số, token, SSRF, lỗi |
| `test_vton.py` | API, hạn mức, worker, thử lại, dọn ảnh |
| `test_vton_adversarial.py` | Tình huống cố tình phá: gửi trùng, đua nhau, file giả, worker bị dừng |
| `test_rules_vton_images.py` | Request thử đồ và ảnh sản phẩm sai luật |
| `integration/test_vton_submission.py` | Gửi cùng lúc trên database thật có khóa dòng. Chỉ chạy trên database dành riêng cho test |

[conftest.py](../backend/tests/conftest.py) trỏ `VTON_FASHN_URL` tới địa chỉ giả và `REDIS_URL` về bộ nhớ, nên test không gọi mô hình thật và không đụng tới Redis của shop. Riêng trên GitHub Actions, test dùng Redis tạm của CI.
