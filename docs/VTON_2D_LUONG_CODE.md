# VTON 2D phía backend: code đi qua đâu, gọi API ở đâu, mỗi đoạn xử lý gì

Tài liệu này chỉ nói về **backend** (`backend/app/`). Cấu hình và giới hạn xem [VTON_2D.md](VTON_2D.md). Cách mô hình thay áo xem [FASHN_VTON_1_5.md](FASHN_VTON_1_5.md).

Số dòng lấy trên nhánh `feat/vton-fashn-open` ngày 2026-12-14. Code đổi thì số dòng sẽ lệch, tên hàm vẫn tìm được. Các đoạn code được rút gọn: `...` là phần lược bớt, vài dòng được gộp lại cho ngắn.

## 1. Bản đồ thư mục

```
backend/app/
├── main.py                     Gắn router, tạo kết nối MinIO và hàng đợi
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
├── vton_worker.py              Tiến trình chạy nền và lịch định kỳ
└── jobs/vton.py                Xử lý một tác vụ, thử lại, dọn ảnh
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
  
  ▼  TIẾN TRÌNH 2: worker (arq)
vton_worker.py                  process_vton_task    nhận ID từ Redis
  ▼
jobs/vton.py                    process_vton_task    giành tác vụ
  ├─► integrations/storage.py   get                  đọc ảnh người, ảnh áo
  ├─► integrations/vton_engine.py  run               GỌI FASHN (4 lời gọi HTTP)
  └─► integrations/storage.py   put                  lưu ảnh kết quả, đổi sang "succeeded"
```

Hai tiến trình không gọi hàm của nhau. Chúng chỉ liên lạc qua **Redis** (ID tác vụ) và **database** (trạng thái).

## 3. Gọi API ở đâu

### 3.1. API mà backend **mở ra** cho bên ngoài gọi vào

Khai trong [router.py](../backend/app/features/vton/router.py#L30), tiền tố `/api/v1/vton`, gắn vào app ở [main.py](../backend/app/main.py#L92).

| Method, đường dẫn | Dòng | Đăng nhập | Hàm ở service | Xử lý gì |
|---|---|---|---|---|
| `GET /products/{id}/eligibility` | 37 | Không | `get_eligibility` | Sản phẩm thử được không |
| `GET /quota` | 52 | Có | `get_quota` | Số lượt còn lại |
| `POST /tasks` | 61 | Có | `create_task` | Tạo tác vụ, trả 202 |
| `GET /tasks` | 99 | Có | `list_tasks` | Lịch sử |
| `GET /tasks/{id}` | 110 | Có | `get_task` | Trạng thái |
| `GET /tasks/{id}/person` | 119 | Có | `read_task_image` | Tải ảnh khách đã gửi |
| `GET /tasks/{id}/result` | 135 | Có | `read_task_image` | Tải ảnh kết quả |
| `DELETE /tasks/{id}` | 151 | Có | `delete_task_images` | Xóa ảnh khách và kết quả |

### 3.2. API mà backend **gọi ra ngoài**

| Gọi tới | Nơi gọi | Để làm gì |
|---|---|---|
| **App FASHN** (HTTP) | [vton_engine.py](../backend/app/integrations/vton_engine.py#L101) | Sinh ảnh thử đồ |
| MinIO | [storage.py](../backend/app/integrations/storage.py#L59) | Lưu, đọc, xóa ảnh |
| Redis | [queue.py](../backend/app/integrations/queue.py#L27) | Xếp hàng tác vụ |

Lời gọi tới mô hình chỉ có **một chỗ duy nhất**, là `vton_engine.py`, và chỉ worker dùng nó. API không bao giờ gọi mô hình.

## 4. Giải thích code theo thứ tự chạy

### 4.1. Khởi tạo: `main.py`

Ở đâu: [main.py](../backend/app/main.py#L62), dòng 62–63 và 92.

```python
application.state.product_storage = MinioProductStorage(application_settings)
application.state.task_queue = create_task_queue(application_settings.redis_url)
...
application.include_router(vton_router)
```

**Xử lý gì:** tạo sẵn kết nối MinIO và Redis một lần khi app khởi động, rồi bật các đường dẫn `/api/v1/vton`.

### 4.2. Nhận request: `router.py`

Ở đâu: [router.py](../backend/app/features/vton/router.py#L61), dòng 61–96.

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
- `Depends(get_current_user)` bắt buộc đăng nhập.
- `Depends` còn lại bơm database, MinIO, hàng đợi vào, nên test thay được bằng bản giả.
- Cuối cùng giao hết cho `service`.

### 4.3. Điều kiện thử đồ: `service.py` và `mapping.py`

Ở đâu: `_eligibility_for`, [service.py](../backend/app/features/vton/service.py#L71).

```python
product = product_service.get_product(db, product_id)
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

Các hàm trong [mapping.py](../backend/app/features/vton/mapping.py):

| Hàm, dòng | Xử lý gì |
|---|---|
| `CATEGORY_CLOTH_TYPES`, 10 | Bảng slug danh mục → `upper`, `lower`, `overall` |
| `PARENT_CLOTH_TYPES`, 29 | Bảng dự phòng theo danh mục cha |
| `garment_photo_type`, 39 | Ảnh loại `on_model` → `model`, còn lại → `flat-lay` |
| `cloth_type_for_category`, 48 | Tra bảng theo danh mục, rồi theo danh mục cha |
| `pick_garment_image`, 60 | Chấm điểm: đúng màu > không gắn màu; `vton_garment` > `flat_lay` > `catalog`; thứ tự nhỏ hơn |
| `pick_image_by_id`, 88 | Lấy đúng ảnh khách chọn, bỏ file SVG |

### 4.4. Tạo tác vụ: `service.create_task`

Ở đâu: [service.py](../backend/app/features/vton/service.py#L217), dòng 217–350.

**Phần 1, chặn sớm.** Chưa đụng tới ảnh:

```python
_require_enabled(settings)                  # tính năng đang bật
if not consent: raise BusinessRuleError(..., code="consent_required")
if idempotency_key:                         # gửi trùng thì trả tác vụ cũ
    existing = _find_by_idempotency_key(db, user, idempotency_key)
    if existing is not None:
        _require_same_request(existing, product_id, variant_id)
        return existing
... # kiểm tra variant_id thuộc đúng product_id
... # _eligibility_for
```

**Phần 2, giới hạn theo người dùng** (dòng 273–293):

```python
db.query(User.id).filter(User.id == user.id).with_for_update().first()   # khóa dòng user
db.execute(update(VtonTask)...values(status="failed", error_code="engine_timeout"))  # bỏ tác vụ treo quá lâu
if _has_active_task(db, user): raise ConflictError(..., code="vton_task_in_progress")
if get_quota(db, settings, user).remaining <= 0: raise TooManyRequestsError(...)
```

**Xử lý gì:** khóa dòng người dùng để hai request cùng lúc không cùng lọt qua kiểm tra. Mỗi người một tác vụ đang chạy, tối đa 10 lượt trong 24 giờ.

**Phần 3, lưu và xếp hàng** (dòng 295–350):

```python
person_bytes = _prepare_person_photo(stream, filename, content_type)
task_id = str(uuid4())
person_object = f"vton/people/{task_id}.jpg"
await asyncio.to_thread(storage.put, person_object, BytesIO(person_bytes), "image/jpeg")

task = VtonTask(id=task_id, status="queued", person_object=person_object,
                garment_object=garment.object_name, consent_at=now, ...)
try:
    db.add(task); db.commit()
except IntegrityError:                       # thua cuộc đua: xóa ảnh vừa lưu
    db.rollback()
    await _delete_quietly(storage, person_object)
    ...
try:
    await queue.enqueue(TASK_JOB_NAME, task.id,
                        queue_name=settings.vton_queue_name, job_id=task.id)
except Exception:                            # Redis lỗi: cron sẽ gửi lại
    logger.exception(...)
return task
```

**Xử lý gì:**

- `asyncio.to_thread` chạy lệnh MinIO (đồng bộ) ở luồng phụ để không chặn server.
- Database ghi **trước**, Redis gửi **sau**. Redis lỗi thì tác vụ vẫn còn, cron gửi lại.
- Chỉ gửi **ID** vào Redis, không gửi ảnh.

### 4.5. Làm sạch ảnh khách: `_prepare_person_photo`

Ở đâu: [service.py](../backend/app/features/vton/service.py#L147), dòng 147–183.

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

Ở đâu: [model.py](../backend/app/features/vton/model.py#L21).

| Cột | Ý nghĩa |
|---|---|
| `id` | UUID của tác vụ |
| `user_id`, `product_id`, `variant_id` | Ai thử món nào |
| `cloth_type` | `upper`, `lower`, `overall` |
| `status` | `queued`, `processing`, `succeeded`, `failed` |
| `attempts`, `error_code` | Số lần đã thử, mã lỗi cuối |
| `person_object`, `garment_object`, `result_object` | **Tên file** trên MinIO, không chứa ảnh |
| `consent_at`, `created_at`, `started_at`, `finished_at`, `purged_at` | Mốc thời gian |

Luật "mỗi người một tác vụ đang chạy" được database ép luôn (dòng 35): SQLite và PostgreSQL dùng unique index có điều kiện; MariaDB dùng cột sinh `active_user_id`, tạo trong [migration](../backend/alembic/versions/d2e3f4a5b6c7_vton_one_active_task_per_user.py).

### 4.7. Đẩy vào hàng đợi: `queue.py`

Ở đâu: [queue.py](../backend/app/integrations/queue.py#L27).

```python
if self._pool is None:                                   # kết nối Redis lần đầu mới mở
    self._pool = await create_pool(parse_redis_settings(self._redis_url))
...
job = await self._pool.enqueue_job(task_name, *args, **options)
```

**Xử lý gì:** gửi việc tên `process_vton_task` vào hàng `vton`. `job_id` bằng ID tác vụ nên gửi hai lần vẫn chỉ có một việc.

### 4.8. Tiến trình worker: `vton_worker.py`

Ở đâu: [vton_worker.py](../backend/app/vton_worker.py#L22). Chạy riêng:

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

class WorkerSettings:
    functions = [process_vton_task]
    cron_jobs = [cron(cron_recover_vton_tasks, second={0, 30}),
                 cron(cron_purge_vton_data, minute={7})]
    max_jobs = 1        # một ảnh mỗi lúc
    max_tries = 1       # ARQ không tự thử lại, jobs/vton.py tự quyết
    keep_result = 0     # để gửi lại được cùng job_id
```

**Xử lý gì:** nhận ID từ Redis, mở phiên database, gọi `jobs/vton.py`. Không bật tiến trình này thì tác vụ nằm ở `queued` mãi. Docker Compose hiện không chạy nó.

### 4.9. Xử lý một tác vụ: `jobs/vton.py`

Ở đâu: `process_vton_task`, [jobs/vton.py](../backend/app/jobs/vton.py#L97), dòng 97–205.

**Giành tác vụ** (`_claim`, dòng 73):

```python
result = db.execute(
    update(VtonTask)
    .where(VtonTask.id == task_id, VtonTask.status == "queued")
    .values(status="processing", started_at=..., attempts=VtonTask.attempts + 1, ...)
)
if result.rowcount != 1:
    return None          # người khác đã giành, bỏ qua
```

**Gom đầu vào, gọi mô hình:**

```python
photo_type = garment_photo_type(db.query(ProductImage.kind)...)     # flat-lay hay model
person  = await asyncio.to_thread(storage.get, person_object)
garment = await asyncio.to_thread(storage.get, garment_object)
try:
    output = await engine.run(person, garment, cloth_type, photo_type)   # ◄ GỌI MÔ HÌNH
except VtonEngineError as error:
    return _retry_or_fail(db, task_id, error.code, retryable=error.retryable, ...)
```

**Lưu kết quả:**

```python
with Image.open(BytesIO(output)) as probe:
    probe.verify()                                    # ảnh phải đọc được
result_object = f"vton/results/{task_id}.png"
await asyncio.to_thread(storage.put, result_object, BytesIO(output), "image/png")
done = _transition(db, task_id, status="succeeded", result_object=result_object, ...)
if not done:                                          # khách đã xóa giữa chừng
    await service._delete_quietly(storage, result_object)
```

`_transition` (dòng 27) chỉ cập nhật khi tác vụ còn `processing` và chưa bị xóa, nên worker không bao giờ làm "sống lại" tác vụ khách đã hủy.

**Thử lại hoạt động thế nào** (`_retry_or_fail`, dòng 48): lỗi tạm thời và mới thử dưới 2 lần thì chỉ đổi trạng thái về `queued`. Hàm này **không** gửi lại vào Redis; cron khôi phục (mỗi 30 giây) làm việc đó.

### 4.10. Gọi mô hình: `vton_engine.py`

Ở đâu: [vton_engine.py](../backend/app/integrations/vton_engine.py#L56). Máy chạy mô hình là `VTON_FASHN_URL` ([config.py](../backend/app/core/config.py#L68)), mặc định `https://fashn-ai-fashn-vton-1-5.hf.space`.

**Chuẩn bị** (`run`, dòng 72):

```python
category = _CATEGORIES.get(cloth_type)        # upper→tops, lower→bottoms, overall→one-pieces
images = [await asyncio.to_thread(_as_png, person),
          await asyncio.to_thread(_as_png, garment)]
async with asyncio.timeout(self._timeout):    # tổng thời gian chờ tối đa
    output = await self._generate(images, category, garment_photo_type)
```

`_as_png` (dòng 179) xoay ảnh theo EXIF, đổi nền trong suốt thành trắng, thu cạnh dài về tối đa 864 px.

**Bốn lời gọi HTTP** (`_generate`, dòng 101):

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

`_wait` (dòng 140) đọc từng dòng của luồng sự kiện:

```python
async for line in stream.aiter_lines():
    if line.startswith("event:"): event = line[len("event:"):].strip()
    elif line.startswith("data:"):
        if event == "complete": return json.loads(line[len("data:"):])[0]
        if event == "error":    raise _failed("FASHN could not generate the picture")
```

**Hai lớp bảo vệ:**

- `_result_url` (dòng 159) chỉ tải từ đúng máy đã cấu hình, không đi theo link sang máy lạ (chống SSRF).
- `VTON_HF_TOKEN` gửi qua header `x-hf-authorization` (dòng 68), không bao giờ ra tới trình duyệt.

**Cache** (`CachedVtonEngine`, dòng 211): tính SHA-256 của (ảnh người, ảnh áo, loại đồ, tên engine), có sẵn thì trả luôn. Chỉ [prewarm_vton.py](../backend/scripts/prewarm_vton.py) được ghi, nên ảnh khách không bị lưu vào cache.

### 4.11. Đọc và xóa kết quả

Ở đâu: [service.py](../backend/app/features/vton/service.py#L365).

| Hàm, dòng | Xử lý gì |
|---|---|
| `get_task`, 365 | Lọc theo cả ID và `user_id`, nên không xem được của người khác |
| `list_tasks`, 380 | Lịch sử, mới nhất trước |
| `read_task_image`, 396 | Đọc ảnh từ MinIO |
| `delete_task_images`, 415 | Từ chối nếu đang `processing`, ngược lại xóa ngay |
| `purge_task`, 431 | Xóa file trên MinIO xong mới xóa tên file trong database |

Ảnh trả về kèm `Cache-Control: private, no-store`. MinIO chỉ mở công khai thư mục `products/*` ([storage.py](../backend/app/integrations/storage.py#L42)), nên ảnh trong `vton/` không có link công khai.

[schemas.py](../backend/app/features/vton/schemas.py#L21) ẩn tên file MinIO khỏi JSON, chỉ trả `has_result` và `has_person_image`.

### 4.12. Cron

| Hàm | Lịch | Xử lý gì |
|---|---|---|
| `recover_vton_tasks`, [dòng 208](../backend/app/jobs/vton.py#L208) | 30 giây | Tác vụ `processing` quá 75 phút: xếp lại hoặc `failed`. Gửi lại mọi tác vụ `queued` cũ hơn 30 giây |
| `purge_expired_vton_data`, [dòng 238](../backend/app/jobs/vton.py#L238) | 1 giờ | Xóa ảnh của tác vụ cũ hơn 24 giờ, tối đa 200 tác vụ mỗi lượt |

## 5. Vòng đời trạng thái

```
          create_task            _claim                 lưu kết quả xong
  (chưa có) ──────► queued ──────────────► processing ──────────────► succeeded
                      ▲                        │
                      └──── lỗi tạm thời ──────┤
                                               └─ hết lượt thử, lỗi vĩnh viễn ─► failed
```

`queued` cũng chuyển thẳng sang `failed` khi khách xóa, khi quá hạn lưu, hoặc khi treo quá lâu.

## 6. Mã lỗi khi worker chạy

| Mã | Khi nào | Thử lại |
|---|---|---|
| `engine_error` | Lỗi mạng, HTTP, app báo lỗi, hết hạn mức GPU, lưu MinIO lỗi | Có |
| `engine_timeout` | Quá `VTON_SERVICE_TIMEOUT_SECONDS`, hoặc treo quá lâu | Có (khi engine báo) |
| `invalid_input` | Ảnh không giải mã được, loại đồ lạ | Không |
| `person_image_missing` | Ảnh khách không còn trên MinIO | Không |
| `garment_unavailable` | Ảnh áo không còn trên MinIO | Không |
| `internal_error` | Lỗi không lường trước, ảnh trả về hỏng | Lỗi lạ thì có, ảnh hỏng thì không |

Trong `jobs/vton.py` còn một nhánh chờ riêng cho mã `engine_unavailable`, nhưng `FashnVtonEngine` hiện không phát mã này nên nhánh đó không chạy.

## 7. Muốn sửa gì thì mở file nào

| Muốn | Mở |
|---|---|
| Đổi máy chạy mô hình | Biến `VTON_FASHN_URL` trong `backend/.env`, không sửa code |
| Đổi số bước, guidance, seed | `integrations/vton_engine.py`, dòng 24–32 |
| Thêm danh mục được thử đồ | `features/vton/mapping.py`, dòng 10–33 |
| Đổi hạn mức, thời gian giữ ảnh, số lần thử | `core/config.py`, dòng 66–83, hoặc biến môi trường |
| Thêm điều kiện kiểm tra ảnh | `features/vton/service.py`, `_prepare_person_photo` |
| Thêm đường dẫn API | `features/vton/router.py`, viết hàm xử lý trong `service.py` |
| Thay mô hình khác | Viết lớp mới theo `VtonEngine` (dòng 42), sửa `create_vton_engine` (dòng 247) |

## 8. Test của phần này

| File trong `backend/tests/` | Kiểm tra |
|---|---|
| `test_vton_fashn.py` | Lời gọi FASHN với máy giả: tham số, token, SSRF, lỗi |
| `test_vton.py` | API, hạn mức, worker, thử lại, dọn ảnh |
| `test_vton_adversarial.py` | Tình huống cố tình phá: gửi trùng, đua nhau, file giả |
| `test_rules_vton_images.py` | Request thử đồ và ảnh sản phẩm sai luật |

[conftest.py](../backend/tests/conftest.py) trỏ `VTON_FASHN_URL` tới địa chỉ giả, nên test không gọi mô hình thật.
