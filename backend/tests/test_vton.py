import asyncio
import time
from datetime import timedelta
from io import BytesIO
from threading import Event
from types import SimpleNamespace

import pytest
from PIL import Image

from app.core.config import get_settings
from app.core.rate_limiter import limiter
from app.core.security import get_current_user
from app.features.categories.model import Category
from app.features.products.model import ProductImage
from app.features.vton import service
from app.features.vton.mapping import cloth_type_for_category, pick_garment_image
from app.features.vton.model import VtonTask
from app.integrations.vton_engine import VtonEngineError, cache_key
from app.jobs import vton as vton_jobs
from tests.factories import make_product
from tests.fake_engine import FakeVtonEngine


def png_bytes(size=(512, 768), color=(120, 140, 160)) -> bytes:
    out = BytesIO()
    Image.new("RGB", size, color).save(out, format="PNG")
    return out.getvalue()


def garment_png() -> bytes:
    image = Image.new("RGB", (400, 500), (255, 255, 255))
    for x in range(80, 320):
        for y in range(60, 440):
            image.putpixel((x, y), (200, 30, 30))
    out = BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


class RecordingQueue:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    async def enqueue(self, task_name, *args, queue_name=None, job_id=None):
        if self.fail:
            raise RuntimeError("redis down")
        self.calls.append((task_name, args, queue_name, job_id))


@pytest.fixture(autouse=True)
def _reset_limiter():
    limiter.reset()
    yield
    limiter.reset()


@pytest.fixture
def queue(client):
    from app.main import app

    original = app.state.task_queue
    app.state.task_queue = RecordingQueue()
    yield app.state.task_queue
    app.state.task_queue = original


def _category(db, slug, parent=None):
    category = Category(name=slug, slug=slug, parent_id=parent.id if parent else None)
    db.add(category)
    db.flush()
    return category


@pytest.fixture
def tee(db_session, product_storage):
    category = _category(db_session, "tops")
    product = make_product(
        db_session,
        name="Vton Tee",
        category_id=category.id,
        auto_create_variant=False,
    )
    from tests.factories import make_variant

    variant = make_variant(
        db_session, product_id=product.id, size="M", color_name="Đỏ", stock_quantity=5
    )
    object_name = "products/demo/tee-do.png"
    product_storage.put(object_name, BytesIO(garment_png()), "image/png")
    db_session.add(
        ProductImage(
            id="img-tee-do",
            product_id=product.id,
            object_name=object_name,
            kind="vton_garment",
            color_name="Đỏ",
        )
    )
    db_session.commit()
    return SimpleNamespace(product=product, variant=variant, garment=object_name)


def _post(client, tee, **overrides):
    data = {"product_id": str(tee.product.id), "variant_id": str(tee.variant.id)}
    data["consent"] = overrides.pop("consent", "true")
    if "processor_key" in overrides:
        data["processor_key"] = overrides.pop("processor_key")
    else:
        data["processor_key"] = (
            client.get("/api/v1/vton/quota").json().get("processor_key", "")
        )
    if "image_id" in overrides:
        data["image_id"] = overrides.pop("image_id")
    files = {
        "person_image": (
            overrides.pop("filename", "me.png"),
            overrides.pop("payload", png_bytes()),
            overrides.pop("content_type", "image/png"),
        )
    }
    return client.post(
        "/api/v1/vton/tasks",
        data=data,
        files=files,
        headers=overrides.pop("headers", {}),
    )


# --- mapping -----------------------------------------------------------------


def test_category_mapping_is_explicit_and_unsupported_by_default(db_session):
    tops = _category(db_session, "tops")
    outerwear = _category(db_session, "outerwear")
    bottoms = _category(db_session, "bottoms")
    dresses = _category(db_session, "dresses-skirts")
    child_of_tops = _category(db_session, "ao-ba-lo", tops)
    accessories = _category(db_session, "phu-kien")
    child_of_unknown = _category(db_session, "khan-choang", accessories)
    legacy = _category(db_session, "ao-thun")

    assert cloth_type_for_category(tops) == "upper"
    assert cloth_type_for_category(outerwear) == "upper"
    assert cloth_type_for_category(bottoms) == "lower"
    assert cloth_type_for_category(dresses) == "overall"
    # A subcategory inherits its parent's group.
    assert cloth_type_for_category(child_of_tops) == "upper"
    # Only the garment groups are supported; old product-type slugs are not.
    assert cloth_type_for_category(accessories) is None
    assert cloth_type_for_category(child_of_unknown) is None
    assert cloth_type_for_category(legacy) is None
    assert cloth_type_for_category(None) is None


def test_garment_picker_requires_raster_and_matching_colour():
    def img(name, kind="flat_lay", color=None, order=0):
        return SimpleNamespace(
            object_name=name, kind=kind, color_name=color, sort_order=order
        )

    svg = img("products/demo/a.svg")
    red = img("products/a-red.png", "vton_garment", "Đỏ")
    generic = img("products/a.jpg")
    assert pick_garment_image([svg], None) is None
    assert pick_garment_image([svg, generic], "Đỏ") is generic
    assert pick_garment_image([svg, generic, red], "đỏ") is red
    assert pick_garment_image([red], "Xanh") is None
    assert pick_garment_image([img("x.png", "model_photo")], None) is None


# --- eligibility ---------------------------------------------------------------


def test_eligibility_reports_support_and_reasons(client, db_session, tee):
    ok = client.get(f"/api/v1/vton/products/{tee.product.id}/eligibility?color=Đỏ")
    assert ok.status_code == 200
    assert ok.json()["eligible"] is True
    assert ok.json()["cloth_type"] == "upper"

    wrong_color = client.get(
        f"/api/v1/vton/products/{tee.product.id}/eligibility?color=Xanh"
    )
    assert wrong_color.json() == {
        **wrong_color.json(),
        "eligible": False,
        "reason": "garment_image_missing",
    }

    plain = make_product(db_session, name="No category")
    db_session.commit()
    unsupported = client.get(f"/api/v1/vton/products/{plain.id}/eligibility")
    assert unsupported.json()["reason"] == "category_unsupported"


def test_selected_photo_is_the_garment_regardless_of_colour(client, db_session, tee):
    photo = ProductImage(
        id="img-gallery",
        product_id=tee.product.id,
        object_name="products/demo/gallery.jpg",
        kind="model_photo",
        color_name="Xanh",
    )
    db_session.add(photo)
    db_session.commit()
    base = f"/api/v1/vton/products/{tee.product.id}/eligibility"
    chosen = client.get(f"{base}?image_id=img-gallery&color=Đỏ")
    assert chosen.json()["eligible"] is True
    missing = client.get(f"{base}?image_id=nope")
    assert missing.json()["eligible"] is False
    assert missing.json()["reason"] == "garment_image_missing"


def test_admin_switch_hides_try_on_for_a_product(client, db_session, tee):
    tee.product.vton_enabled = False
    db_session.commit()
    off = client.get(f"/api/v1/vton/products/{tee.product.id}/eligibility?color=Đỏ")
    assert off.json()["eligible"] is False
    assert off.json()["reason"] == "disabled_by_admin"


@pytest.mark.usefixtures("mock_admin_auth")
def test_admin_sees_what_a_draft_still_needs(client, db_session, tee):
    tee.product.is_active = False
    db_session.query(ProductImage).delete()
    db_session.commit()
    url = f"/api/v1/vton/products/{tee.product.id}/eligibility"

    no_photo = client.get(url)
    assert no_photo.status_code == 200
    assert no_photo.json()["reason"] == "garment_image_missing"

    db_session.add(
        ProductImage(
            id="img-draft",
            product_id=tee.product.id,
            object_name=tee.garment,
            kind="flat_lay",
        )
    )
    db_session.commit()
    ready = client.get(url).json()
    assert (ready["eligible"], ready["reason"]) == (False, "product_hidden")


@pytest.mark.usefixtures("mock_admin_auth")
def test_admin_sees_that_a_product_without_variants_is_hidden(client, db_session, tee):
    url = f"/api/v1/vton/products/{tee.product.id}/eligibility"
    assert client.get(url).json()["eligible"] is True
    tee.variant.is_active = False
    db_session.commit()
    assert client.get(url).json()["reason"] == "product_hidden"


@pytest.mark.usefixtures("mock_user_auth")
def test_shopper_learns_nothing_about_a_draft(client, db_session, tee):
    tee.product.is_active = False
    db_session.commit()
    draft = client.get(f"/api/v1/vton/products/{tee.product.id}/eligibility")
    assert draft.status_code == 404
    assert draft.json()["code"] == "product_not_found"


def test_admin_cannot_start_a_try_on_for_a_draft(
    client, db_session, mock_admin_auth, monkeypatch, queue, tee
):
    monkeypatch.setitem(
        client.app.dependency_overrides, get_current_user, lambda: mock_admin_auth
    )
    tee.product.is_active = False
    db_session.commit()
    assert _post(client, tee).status_code == 404
    assert queue.calls == []


def test_cloth_types_setting_limits_try_on(client, db_session, monkeypatch, tee):
    jeans = make_product(
        db_session,
        name="Vton Jeans",
        category_id=_category(db_session, "bottoms").id,
    )
    db_session.add(
        ProductImage(
            id="img-jeans",
            product_id=jeans.id,
            object_name="products/demo/jeans.png",
            kind="vton_garment",
        )
    )
    db_session.commit()
    original = client.app.state.settings
    limited = original.model_copy(update={"vton_cloth_types": "upper"})
    monkeypatch.setattr(client.app.state, "settings", limited)

    lower = client.get(f"/api/v1/vton/products/{jeans.id}/eligibility").json()
    assert lower["eligible"] is False
    assert lower["reason"] == "cloth_type_disabled"
    upper = client.get(f"/api/v1/vton/products/{tee.product.id}/eligibility").json()
    assert upper["eligible"] is True


# --- task creation -------------------------------------------------------------


def test_create_task_requires_login(client, tee):
    assert _post(client, tee).status_code == 401


def test_create_task_requires_consent(client, mock_user_auth, queue, tee):
    response = _post(client, tee, consent="false")
    assert response.status_code == 400
    assert response.json()["code"] == "consent_required"
    assert queue.calls == []


def test_create_task_stores_private_stripped_photo_and_enqueues(
    client, db_session, mock_user_auth, queue, product_storage, tee
):
    response = _post(client, tee)
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "queued"
    assert body["cloth_type"] == "upper"
    assert "person_object" not in body and "result_object" not in body

    task = db_session.get(VtonTask, body["id"])
    assert task.person_object.startswith("vton/people/")
    assert not task.person_object.startswith("products/")
    assert task.garment_object == tee.garment
    assert task.consent_at is not None
    assert queue.calls == [("process_vton_task", (task.id,), "vton", task.id)]
    stored = Image.open(BytesIO(product_storage.get(task.person_object)))
    assert stored.format == "JPEG"
    assert not stored.getexif()


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"payload": b"not an image", "filename": "x.png"}, "invalid_person_image"),
        (
            {"payload": png_bytes((100, 200)), "filename": "x.png"},
            "person_image_too_small",
        ),
        (
            {"payload": png_bytes((600, 300)), "filename": "x.png"},
            "person_image_not_portrait",
        ),
        (
            {"payload": png_bytes(), "filename": "x.gif", "content_type": "image/gif"},
            "invalid_person_image",
        ),
    ],
)
def test_create_task_rejects_bad_photos(
    client, mock_user_auth, queue, tee, kwargs, code
):
    response = _post(client, tee, **kwargs)
    assert response.status_code == 400
    assert response.json()["code"] == code
    assert queue.calls == []


def test_create_task_rejects_unsupported_product_and_foreign_variant(
    client, db_session, mock_user_auth, queue, tee
):
    plain = make_product(db_session, name="Plain")
    db_session.commit()
    response = client.post(
        "/api/v1/vton/tasks",
        data={"product_id": str(plain.id), "consent": "true"},
        files={"person_image": ("me.png", png_bytes(), "image/png")},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "vton_unsupported_product"

    other = make_product(db_session, name="Other")
    db_session.commit()
    response = client.post(
        "/api/v1/vton/tasks",
        data={
            "product_id": str(tee.product.id),
            "variant_id": str(other.variants[0].id),
            "consent": "true",
        },
        files={"person_image": ("me.png", png_bytes(), "image/png")},
    )
    assert response.status_code == 404
    assert response.json()["code"] == "variant_not_found"


def test_only_one_active_task_and_idempotent_replay(client, mock_user_auth, queue, tee):
    first = _post(client, tee, headers={"Idempotency-Key": "abc-123"})
    assert first.status_code == 202
    replay = _post(client, tee, headers={"Idempotency-Key": "abc-123"})
    assert replay.status_code == 202
    assert replay.json()["id"] == first.json()["id"]
    assert len(queue.calls) == 1

    second = _post(client, tee, headers={"Idempotency-Key": "other"})
    assert second.status_code == 409
    assert second.json()["code"] == "vton_task_in_progress"


def test_daily_quota_is_enforced(client, db_session, mock_user_auth, queue, tee):
    limit = get_settings().vton_daily_quota
    for _ in range(limit):
        db_session.add(
            VtonTask(
                id=f"old-{_}",
                user_id=mock_user_auth.id,
                product_id=tee.product.id,
                cloth_type="upper",
                status="succeeded",
                engine="mock",
                garment_object=tee.garment,
                consent_at=service.utcnow(),
                created_at=service.utcnow() - timedelta(hours=2),
            )
        )
    db_session.commit()
    quota = client.get("/api/v1/vton/quota").json()
    assert quota["remaining"] == 0

    response = _post(client, tee)
    assert response.status_code == 429
    assert response.json()["code"] == "vton_quota_exceeded"


def test_enqueue_failure_keeps_durable_task_for_recovery(
    client, db_session, mock_user_auth, queue, tee
):
    queue.fail = True
    response = _post(client, tee)
    assert response.status_code == 202
    task = db_session.get(VtonTask, response.json()["id"])
    assert task.status == "queued"
    task.created_at = service.utcnow() - timedelta(minutes=5)
    db_session.commit()
    assert vton_jobs.recover_vton_tasks(db_session, get_settings()) == [task.id]


def test_a_silent_redis_does_not_keep_the_shopper_waiting(
    client, mock_user_auth, queue, tee, monkeypatch
):
    """ARQ keeps trying to connect for seconds; the task is already saved by then."""

    async def still_connecting(*_args, **_kwargs):
        await asyncio.sleep(5)

    monkeypatch.setattr(service, "ENQUEUE_TIMEOUT_SECONDS", 0.05, raising=False)
    queue.enqueue = still_connecting
    started = time.monotonic()
    assert _post(client, tee).status_code == 202
    assert time.monotonic() - started < 3


@pytest.mark.parametrize("failure", ["refuses", "hangs"])
def test_a_photo_store_that_is_down_gives_a_clear_error_soon(
    client,
    db_session,
    mock_user_auth,
    queue,
    product_storage,
    tee,
    monkeypatch,
    failure,
):
    """The MinIO client alone keeps trying for about half a minute."""
    stuck = Event()

    def put(*_args):
        if failure == "hangs":
            stuck.wait(5)
        raise OSError("no answer from the photo store")

    monkeypatch.setattr(service, "UPLOAD_TIMEOUT_SECONDS", 0.05, raising=False)
    product_storage.put = put
    started = time.monotonic()
    try:
        response = _post(client, tee)
    finally:
        stuck.set()

    assert time.monotonic() - started < 3
    assert response.status_code == 503
    assert response.json()["code"] == "vton_storage_unavailable"
    assert db_session.query(VtonTask).count() == 0
    assert queue.calls == []


def test_a_refused_submission_leaves_no_photo_behind(
    client, mock_user_auth, queue, product_storage, tee
):
    first = _post(client, tee).json()["id"]
    refused = _post(client, tee)

    assert refused.json()["code"] == "vton_task_in_progress"
    kept = set(product_storage.put_objects) - set(product_storage.deleted)
    photos = [name for name in kept if name.startswith("vton/people/")]
    assert photos == [f"vton/people/{first}.jpg"]


# --- worker + ownership --------------------------------------------------------


def _run_job(db_session, product_storage, task_id, engine=None):
    return asyncio.run(
        vton_jobs.process_vton_task(
            db_session,
            product_storage,
            engine or FakeVtonEngine(),
            get_settings(),
            task_id,
        )
    )


def test_full_flow_and_private_download(
    client, db_session, mock_user_auth, queue, product_storage, tee
):
    task_id = _post(client, tee).json()["id"]
    assert _run_job(db_session, product_storage, task_id) == "succeeded"
    assert _run_job(db_session, product_storage, task_id) == "skipped"

    body = client.get(f"/api/v1/vton/tasks/{task_id}").json()
    assert body["status"] == "succeeded"
    assert body["has_result"] is True

    result = client.get(f"/api/v1/vton/tasks/{task_id}/result")
    assert result.status_code == 200
    assert result.headers["content-type"] == "image/png"
    assert result.headers["cache-control"] == "private, no-store"
    assert Image.open(BytesIO(result.content)).size == (768, 1024)
    assert client.get(f"/api/v1/vton/tasks/{task_id}/person").status_code == 200

    listing = client.get("/api/v1/vton/tasks").json()
    assert listing["total"] == 1


def test_consent_identifies_the_processor_and_rejects_an_outdated_destination(
    client, mock_user_auth, queue, product_storage, tee
):
    quota = client.get("/api/v1/vton/quota").json()
    assert quota["processor"] == "fashn.invalid"
    old_key = quota["processor_key"]
    original = client.app.state.settings
    client.app.state.settings = original.model_copy(
        update={"vton_fashn_url": "https://processor.example/endpoint?token=private"}
    )
    try:
        changed = client.get("/api/v1/vton/quota").json()
        assert changed["processor"] == "processor.example"
        assert changed["processor_key"] != old_key
        response = _post(client, tee, processor_key=old_key)
        assert response.status_code == 409
        assert response.json()["code"] == "consent_required"
        assert queue.calls == []
        assert not any(k.startswith("vton/") for k in product_storage.put_objects)
        assert (
            _post(client, tee, processor_key=changed["processor_key"]).status_code
            == 202
        )
    finally:
        client.app.state.settings = original


@pytest.mark.parametrize("via_recovery", [False, True])
@pytest.mark.parametrize(
    ("case", "expected_code"),
    [
        ("old_model", "consent_required"),
        ("old_consent", "consent_required"),
        ("different_server", "consent_required"),
        ("expired", "expired"),
        ("upload_deadline", "expired"),
        ("disabled", "vton_disabled"),
    ],
)
def test_unsafe_task_never_reaches_the_processor(
    client,
    db_session,
    mock_user_auth,
    queue,
    product_storage,
    tee,
    case,
    expected_code,
    via_recovery,
):
    task_id = _post(client, tee).json()["id"]
    task = db_session.get(VtonTask, task_id)
    task.created_at = service.utcnow() - timedelta(minutes=5)
    settings = get_settings()
    if case == "old_model":
        task.engine = "mock"
    elif case == "old_consent":
        task.processor_key = None
    elif case == "different_server":
        settings = settings.model_copy(update={"vton_fashn_url": "https://new.invalid"})
    elif case == "expired":
        task.created_at = service.utcnow() - timedelta(hours=25)
    elif case == "upload_deadline":
        task.expires_at = service.utcnow() - timedelta(minutes=1)
    elif case == "disabled":
        settings = settings.model_copy(update={"vton_enabled": False})
    db_session.commit()

    class NoUpload(FakeVtonEngine):
        async def run(self, *_args):
            pytest.fail("A private photo would have been sent to the processor")

    if via_recovery:
        assert vton_jobs.recover_vton_tasks(db_session, settings) == []
    else:
        asyncio.run(
            vton_jobs.process_vton_task(
                db_session, product_storage, NoUpload(), settings, task_id
            )
        )
    db_session.refresh(task)
    assert (task.status, task.error_code) == ("failed", expected_code)
    assert task.attempts == 0
    assert task.finished_at is not None
    assert task.result_object is None


def test_retention_deadline_cancels_slow_preprocessing_before_upload(
    client, db_session, mock_user_auth, queue, product_storage, tee, monkeypatch
):
    task_id = _post(client, tee).json()["id"]
    task = db_session.get(VtonTask, task_id)
    now = service.utcnow()
    monkeypatch.setattr(service, "utcnow", lambda: now)
    task.expires_at = now + timedelta(milliseconds=50)
    db_session.commit()

    class SlowPreprocessing(FakeVtonEngine):
        async def run(self, *_args):
            await asyncio.sleep(0.2)
            pytest.fail("Upload started after the permitted processing time")

    assert (
        _run_job(db_session, product_storage, task_id, SlowPreprocessing()) == "failed"
    )
    db_session.refresh(task)
    assert task.error_code == "expired"
    assert task.result_object is None


def test_expired_task_is_no_longer_readable_while_storage_cleanup_is_pending(
    client, db_session, mock_user_auth, queue, product_storage, tee
):
    task_id = _post(client, tee).json()["id"]
    assert _run_job(db_session, product_storage, task_id) == "succeeded"
    task = db_session.get(VtonTask, task_id)
    task.created_at = service.utcnow() - timedelta(hours=25)
    db_session.commit()
    assert client.get("/api/v1/vton/tasks").json()["total"] == 0
    for suffix in ("", "/person", "/result"):
        assert client.get(f"/api/v1/vton/tasks/{task_id}{suffix}").status_code == 404
    assert client.delete(f"/api/v1/vton/tasks/{task_id}").status_code == 204


@pytest.mark.parametrize(
    ("new_hours", "legacy", "expired"),
    [(48, False, True), (12, False, True), (48, True, False), (12, True, True)],
)
def test_retention_respects_both_the_upload_promise_and_current_settings(
    client,
    db_session,
    mock_user_auth,
    queue,
    product_storage,
    tee,
    monkeypatch,
    new_hours,
    legacy,
    expired,
):
    task_id = _post(client, tee).json()["id"]
    assert _run_job(db_session, product_storage, task_id) == "succeeded"
    task = db_session.get(VtonTask, task_id)
    objects = {task.person_object, task.result_object}
    if legacy:
        task.expires_at = None
        db_session.commit()
    # At the exact earlier deadline, neither lookup nor cleanup may grant extra time.
    now = task.created_at + timedelta(hours=min(24, new_hours))
    monkeypatch.setattr(service, "utcnow", lambda: now)
    settings = get_settings().model_copy(update={"vton_retention_hours": new_hours})
    monkeypatch.setattr(client.app.state, "settings", settings)
    assert client.get("/api/v1/vton/tasks").json()["total"] == (0 if expired else 1)
    for suffix in ("", "/person", "/result"):
        response = client.get(f"/api/v1/vton/tasks/{task_id}{suffix}")
        assert response.status_code == (404 if expired else 200)
    count = asyncio.run(
        vton_jobs.purge_expired_vton_data(db_session, product_storage, settings)
    )
    assert count == (1 if expired else 0)
    assert set(product_storage.deleted) == (objects if expired else set())


def test_recent_worker_start_is_not_retired_for_a_long_queue_wait(
    client, db_session, mock_user_auth, queue, tee
):
    task_id = _post(client, tee).json()["id"]
    task = db_session.get(VtonTask, task_id)
    task.created_at = service.utcnow() - timedelta(hours=2)
    task.started_at = service.utcnow()
    task.status = "processing"
    db_session.commit()
    assert _post(client, tee).status_code == 409
    db_session.refresh(task)
    assert task.status == "processing"


def test_other_users_cannot_read_or_delete_a_task(
    client, db_session, mock_user_auth, queue, product_storage, tee
):
    from app.core.security import get_current_user
    from app.features.users.model import User
    from app.main import app

    task_id = _post(client, tee).json()["id"]
    _run_job(db_session, product_storage, task_id)

    stranger = User(
        id=777,
        username="stranger",
        email="stranger@test.com",
        password_hash="x",
        role="customer",
    )
    db_session.add(stranger)
    db_session.commit()
    app.dependency_overrides[get_current_user] = lambda: stranger
    for method, path in (
        ("get", f"/api/v1/vton/tasks/{task_id}"),
        ("get", f"/api/v1/vton/tasks/{task_id}/result"),
        ("get", f"/api/v1/vton/tasks/{task_id}/person"),
        ("delete", f"/api/v1/vton/tasks/{task_id}"),
    ):
        assert getattr(client, method)(path).status_code == 404, path
    assert client.get("/api/v1/vton/tasks").json()["total"] == 0


def test_delete_erases_objects_but_keeps_quota_row(
    client, db_session, mock_user_auth, queue, product_storage, tee
):
    task_id = _post(client, tee).json()["id"]
    _run_job(db_session, product_storage, task_id)
    task = db_session.get(VtonTask, task_id)
    person, result = task.person_object, task.result_object

    assert client.delete(f"/api/v1/vton/tasks/{task_id}").status_code == 204
    assert {person, result} <= set(product_storage.deleted)
    assert client.get(f"/api/v1/vton/tasks/{task_id}").status_code == 404
    assert client.get("/api/v1/vton/quota").json()["used"] == 1


def test_non_retryable_engine_error_fails_task(
    client, db_session, mock_user_auth, queue, product_storage, tee
):
    class NoPerson:
        name = FakeVtonEngine.name

        async def run(self, *_):
            raise VtonEngineError("none", code="no_person_detected", retryable=False)

    task_id = _post(client, tee).json()["id"]
    assert _run_job(db_session, product_storage, task_id, NoPerson()) == "failed"
    db_session.expire_all()
    task = db_session.get(VtonTask, task_id)
    assert (task.status, task.error_code) == ("failed", "no_person_detected")


def test_retryable_engine_error_requeues_until_attempts_exhausted(
    client, db_session, mock_user_auth, queue, product_storage, tee
):
    class Flaky:
        name = FakeVtonEngine.name

        async def run(self, *_):
            raise VtonEngineError("boom", code="engine_error", retryable=True)

    task_id = _post(client, tee).json()["id"]
    attempts = get_settings().vton_max_attempts
    outcomes = []
    for _ in range(attempts):
        outcomes.append(_run_job(db_session, product_storage, task_id, Flaky()))
        db_session.expire_all()
    assert outcomes == ["requeued"] * (attempts - 1) + ["failed"]
    assert db_session.get(VtonTask, task_id).error_code == "engine_error"


def test_engine_still_starting_waits_without_burning_attempts(
    client, db_session, mock_user_auth, queue, product_storage, tee
):
    class Down:
        name = FakeVtonEngine.name

        async def run(self, *_):
            raise VtonEngineError("down", code="engine_unavailable", retryable=True)

    task_id = _post(client, tee).json()["id"]
    for _ in range(get_settings().vton_max_attempts + 2):
        assert _run_job(db_session, product_storage, task_id, Down()) == "requeued"
        db_session.expire_all()
    task = db_session.get(VtonTask, task_id)
    assert (task.status, task.attempts) == ("queued", 0)

    # ...but never forever: past the stale threshold, normal attempts apply again.
    task.created_at = service.utcnow() - timedelta(
        minutes=get_settings().vton_stale_processing_minutes + 1
    )
    db_session.commit()
    outcomes = []
    for _ in range(get_settings().vton_max_attempts):
        outcomes.append(_run_job(db_session, product_storage, task_id, Down()))
        db_session.expire_all()
    assert outcomes[-1] == "failed"
    assert db_session.get(VtonTask, task_id).error_code == "engine_unavailable"


def test_missing_garment_object_fails_with_clear_code(
    client, db_session, mock_user_auth, queue, product_storage, tee
):
    task_id = _post(client, tee).json()["id"]
    task = db_session.get(VtonTask, task_id)
    task.garment_object = "products/gone.png"
    db_session.commit()
    assert _run_job(db_session, product_storage, task_id) == "failed"
    db_session.expire_all()
    assert db_session.get(VtonTask, task_id).error_code == "garment_unavailable"


def test_recovery_fails_or_requeues_stale_processing_tasks(
    client, db_session, mock_user_auth, queue, tee
):
    settings = get_settings()
    stale = service.utcnow() - timedelta(
        minutes=settings.vton_stale_processing_minutes + 1
    )

    def make(task_id, attempts):
        db_session.add(
            VtonTask(
                id=task_id,
                user_id=mock_user_auth.id,
                product_id=tee.product.id,
                cloth_type="upper",
                status="processing",
                engine=FakeVtonEngine.name,
                processor_key=service.processor_fingerprint(settings),
                attempts=attempts,
                garment_object=tee.garment,
                consent_at=stale,
                created_at=stale,
                started_at=stale,
            )
        )

    # One active task per user is a DB invariant, so exercise the cases in turn.
    make("stuck-final", settings.vton_max_attempts)
    db_session.commit()
    assert vton_jobs.recover_vton_tasks(db_session, settings) == []
    assert db_session.get(VtonTask, "stuck-final").error_code == "engine_timeout"

    make("stuck-retry", 1)
    db_session.commit()
    assert vton_jobs.recover_vton_tasks(db_session, settings) == ["stuck-retry"]


def test_retention_purges_old_finished_tasks(
    client, db_session, mock_user_auth, queue, product_storage, tee
):
    task_id = _post(client, tee).json()["id"]
    _run_job(db_session, product_storage, task_id)
    task = db_session.get(VtonTask, task_id)
    person, result = task.person_object, task.result_object
    task.created_at = service.utcnow() - timedelta(
        hours=get_settings().vton_retention_hours + 1
    )
    db_session.commit()

    purged = asyncio.run(
        vton_jobs.purge_expired_vton_data(db_session, product_storage, get_settings())
    )
    assert purged == 1
    assert {person, result} <= set(product_storage.deleted)
    db_session.expire_all()
    task = db_session.get(VtonTask, task_id)
    assert task.person_object is None and task.result_object is None
    assert task.purged_at is not None


def test_retention_also_deletes_private_files_that_have_no_row(
    db_session, product_storage
):
    """A process killed between storing a photo and saving its row leaves only the file."""
    old = service.utcnow() - timedelta(hours=get_settings().vton_retention_hours + 1)
    for name in (
        "vton/people/lost.jpg",
        "vton/results/lost-1.png",
        "vton/cache/demo.png",
        "products/1/photo.png",
    ):
        product_storage.put(name, BytesIO(b"x"), "image/png")
        product_storage.written_at[name] = old
    product_storage.put("vton/people/uploading-now.jpg", BytesIO(b"x"), "image/jpeg")

    asyncio.run(
        vton_jobs.purge_expired_vton_data(db_session, product_storage, get_settings())
    )
    assert product_storage.deleted == [
        "vton/people/lost.jpg",
        "vton/results/lost-1.png",
    ]


def test_default_timeouts_allow_long_generation_and_stay_consistent():
    settings = get_settings()
    assert settings.vton_service_timeout_seconds >= 3600
    # Recovery must never fail a task that is still legitimately running.
    assert (
        settings.vton_stale_processing_minutes * 60
        > settings.vton_service_timeout_seconds + 60
    )


def test_settings_reject_stale_threshold_below_engine_timeout():
    from app.core.config import Settings

    base = get_settings().model_dump()
    base["vton_stale_processing_minutes"] = 5
    base["vton_service_timeout_seconds"] = 3600
    with pytest.raises(ValueError, match="vton_stale_processing_minutes"):
        Settings.model_validate(base)


def test_vton_worker_alone_can_configure_all_mappers():
    """The worker container never imports the routers; it must map every model itself."""
    import os
    import subprocess
    import sys

    code = (
        "import app.vton_worker\n"
        "from sqlalchemy.orm import configure_mappers\n"
        "configure_mappers()\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env={**os.environ},
    )
    assert result.returncode == 0, result.stderr[-800:]


def test_arq_may_run_a_stopped_job_again():
    """With one try ARQ drops a job cut short by a restart; the shopper then waits
    for the recovery cron instead of being served as soon as the worker is back."""
    from app.vton_worker import WorkerSettings

    assert WorkerSettings.max_tries > 1


@pytest.mark.parametrize(
    ("kind", "photo_type"),
    [
        ("on_model", "model"),
        ("flat_lay", "flat-lay"),
        ("vton_garment", "flat-lay"),
        # The admin uploader's default label: in practice these are garment-only.
        ("model_photo", "flat-lay"),
    ],
)
def test_the_model_is_told_whether_someone_is_wearing_the_garment(
    client, db_session, mock_user_auth, queue, product_storage, tee, kind, photo_type
):
    db_session.get(ProductImage, "img-tee-do").kind = kind
    db_session.commit()
    seen = []

    class Recording(FakeVtonEngine):
        async def run(self, person, garment, cloth_type, garment_photo_type="flat-lay"):
            seen.append(garment_photo_type)
            return await super().run(person, garment, cloth_type)

    task_id = _post(client, tee, image_id="img-tee-do").json()["id"]

    assert _run_job(db_session, product_storage, task_id, Recording()) == "succeeded"
    assert seen == [photo_type]


def test_cached_results_are_separate_for_each_photo_type():
    flat = cache_key(b"p", b"g", "upper", "e")

    assert cache_key(b"p", b"g", "upper", "e", "flat-lay") == flat
    assert cache_key(b"p", b"g", "upper", "e", "model") != flat
