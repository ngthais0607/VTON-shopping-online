import asyncio
import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import PurePosixPath
from typing import BinaryIO
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi.concurrency import run_in_threadpool
from PIL import Image, ImageOps
from sqlalchemy import and_, or_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import (
    BusinessRuleError,
    ConflictError,
    ResourceNotFoundError,
    ServiceUnavailableError,
    TooManyRequestsError,
)
from app.features.products import images as product_images
from app.features.products import service as product_service
from app.features.products.model import ProductImage
from app.features.products.variant_model import ProductVariant
from app.features.users.model import User
from app.features.vton.mapping import (
    cloth_type_for_category,
    pick_garment_image,
    pick_image_by_id,
)
from app.features.vton.model import VtonTask
from app.features.vton.schemas import (
    VtonEligibilityResponse,
    VtonQuotaResponse,
)
from app.integrations.queue import TaskQueue
from app.integrations.storage import ProductStorage
from app.integrations.vton_engine import ENGINE_NAME

logger = logging.getLogger(__name__)

TASK_JOB_NAME = "process_vton_task"
# ARQ retries a dead Redis for several seconds. The recovery cron re-sends anyway.
ENQUEUE_TIMEOUT_SECONDS = 2
# The MinIO client alone would keep trying for about half a minute.
UPLOAD_TIMEOUT_SECONDS = 10
ACTIVE_STATUSES = ("queued", "processing")
MIN_PERSON_SIDE = 256
MAX_PERSON_BYTES = product_images.MAX_IMAGE_SIZE_BYTES
# Person photos and results are private: never cached by browsers or proxies.
PRIVATE_IMAGE_HEADERS = {"Cache-Control": "private, no-store"}


@dataclass(frozen=True)
class ImagePayload:
    content: bytes
    media_type: str


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _require_enabled(settings: Settings) -> None:
    if not settings.vton_enabled:
        raise ServiceUnavailableError(
            "Virtual try-on is currently disabled", code="vton_disabled"
        )


# --- eligibility -----------------------------------------------------------


def _eligibility_for(
    db: Session,
    settings: Settings,
    product_id: int,
    color: str | None,
    image_id: str | None = None,
    is_admin: bool = False,
):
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
        # The shopper picked a specific photo: it is the garment, colour is irrelevant.
        garment = pick_image_by_id(product.images, image_id)
    else:
        garment = pick_garment_image(product.images, color)
    if garment is None:
        return product, cloth_type, None, "garment_image_missing"
    return product, cloth_type, garment, None


def get_eligibility(
    db: Session,
    settings: Settings,
    product_id: int,
    color: str | None = None,
    image_id: str | None = None,
    is_admin: bool = False,
) -> VtonEligibilityResponse:
    if not settings.vton_enabled:
        return VtonEligibilityResponse(
            eligible=False,
            reason="vton_disabled",
            engine=ENGINE_NAME,
            daily_quota=settings.vton_daily_quota,
        )
    product, cloth_type, _, reason = _eligibility_for(
        db, settings, product_id, color, image_id, is_admin
    )
    if reason is None and not product_service.is_in_store(product):
        # Only an admin gets this far: for shoppers the product does not exist.
        reason = "product_hidden"
    return VtonEligibilityResponse(
        eligible=reason is None,
        cloth_type=cloth_type,
        reason=reason,
        engine=ENGINE_NAME,
        daily_quota=settings.vton_daily_quota,
    )


# --- quota -----------------------------------------------------------------


def processor_fingerprint(settings: Settings) -> str:
    """Bind approval to the exact endpoint and retention policy, without storing its URL."""
    endpoint = settings.vton_fashn_url.rstrip("/")
    policy = f"{ENGINE_NAME}\n{endpoint}\n{settings.vton_retention_hours}"
    return hashlib.sha256(policy.encode()).hexdigest()


def expired_tasks(settings: Settings):
    """Use the earlier deadline. Legacy uploads have only the current policy."""
    now = utcnow()
    return or_(
        VtonTask.created_at <= now - timedelta(hours=settings.vton_retention_hours),
        and_(VtonTask.expires_at.is_not(None), VtonTask.expires_at <= now),
    )


def retention_deadline(task: VtonTask, settings: Settings) -> datetime:
    current = task.created_at + timedelta(hours=settings.vton_retention_hours)
    return min(current, task.expires_at) if task.expires_at is not None else current


def get_quota(db: Session, settings: Settings, user: User) -> VtonQuotaResponse:
    since = utcnow() - timedelta(hours=24)
    used = (
        db.query(VtonTask)
        .filter(VtonTask.user_id == user.id, VtonTask.created_at >= since)
        .count()
    )
    return VtonQuotaResponse(
        limit=settings.vton_daily_quota,
        used=used,
        remaining=max(0, settings.vton_daily_quota - used),
        retention_hours=settings.vton_retention_hours,
        processor=urlsplit(settings.vton_fashn_url).hostname or "",
        processor_key=processor_fingerprint(settings),
    )


# --- person photo ----------------------------------------------------------


def _prepare_person_photo(stream: BinaryIO, filename: str, content_type: str) -> bytes:
    """Validate, strip metadata (EXIF/GPS) and re-encode the uploaded photo."""
    payload = stream.read(MAX_PERSON_BYTES + 1)
    if not payload:
        raise BusinessRuleError("Photo cannot be empty", code="invalid_person_image")
    if len(payload) > MAX_PERSON_BYTES:
        raise BusinessRuleError("Photo must not exceed 5MB", code="image_too_large")

    sniffed = product_images.sniff_image_type(payload[:16])
    spec = product_images.SUPPORTED_IMAGE_FORMATS.get(sniffed or "")
    extension = PurePosixPath(filename.replace("\\", "/")).suffix.lower()
    if (
        spec is None
        or extension not in spec["extensions"]
        or content_type.lower() not in spec["content_types"]
    ):
        raise BusinessRuleError(
            "Photo must be a PNG, JPEG, or WebP file", code="invalid_person_image"
        )
    product_images.validate_image_content(payload, label="Photo")

    with Image.open(BytesIO(payload)) as raw:
        oriented = ImageOps.exif_transpose(raw).convert("RGB")
    width, height = oriented.size
    if min(width, height) < MIN_PERSON_SIDE:
        raise BusinessRuleError(
            f"Photo must be at least {MIN_PERSON_SIDE} pixels on each side",
            code="person_image_too_small",
        )
    if height < width:
        raise BusinessRuleError(
            "Use a portrait photo (taller than wide) showing your full upper body",
            code="person_image_not_portrait",
        )
    out = BytesIO()
    oriented.save(out, format="JPEG", quality=92)
    return out.getvalue()


# --- task lifecycle --------------------------------------------------------


def _find_by_idempotency_key(db: Session, user: User, key: str) -> VtonTask | None:
    return (
        db.query(VtonTask)
        .filter(VtonTask.user_id == user.id, VtonTask.idempotency_key == key)
        .first()
    )


def _has_active_task(db: Session, user: User) -> bool:
    return (
        db.query(VtonTask.id)
        .filter(VtonTask.user_id == user.id, VtonTask.status.in_(ACTIVE_STATUSES))
        .first()
        is not None
    )


async def create_task(
    db: Session,
    storage: ProductStorage,
    queue: TaskQueue,
    settings: Settings,
    user: User,
    *,
    product_id: int,
    variant_id: int | None,
    image_id: str | None = None,
    stream: BinaryIO,
    filename: str,
    content_type: str,
    consent: bool,
    processor_key: str | None,
    idempotency_key: str | None,
) -> VtonTask:
    _require_enabled(settings)
    if not consent:
        raise BusinessRuleError(
            "You must consent to processing your photo", code="consent_required"
        )

    async def replay(existing: VtonTask, prepared: bytes | None = None) -> VtonTask:
        """A retry must match both photos and must still have a readable task."""
        conflict = ConflictError(
            "Idempotency-Key was already used for a different or erased try-on",
            code="idempotency_key_conflict",
        )
        if (
            existing.product_id != product_id
            or existing.variant_id != variant_id
            or existing.processor_key != processor_key
            or existing.purged_at is not None
            or not existing.person_object
            or retention_deadline(existing, settings) <= utcnow()
        ):
            raise conflict
        if image_id is not None:
            selected = db.get(ProductImage, image_id)
            if (
                selected is None
                or selected.product_id != product_id
                or selected.object_name != existing.garment_object
            ):
                raise conflict
        # Only replays need a comparison. Reuse the prepared JPEG if we
        # already read the upload and lost a concurrent INSERT race.
        if prepared is None:
            prepared = await asyncio.to_thread(
                _prepare_person_photo, stream, filename, content_type
            )
        try:
            original = await asyncio.to_thread(storage.get, existing.person_object)
        except Exception as error:
            raise ServiceUnavailableError(
                "Could not verify the previous try-on. Please try again.",
                code="vton_replay_unavailable",
            ) from error
        if prepared != original:
            raise conflict
        return existing

    if idempotency_key:
        existing = _find_by_idempotency_key(db, user, idempotency_key)
        if existing is not None:
            return await replay(existing)

    color_name: str | None = None
    if variant_id is not None:
        variant = (
            db.query(ProductVariant)
            .filter(
                ProductVariant.id == variant_id,
                ProductVariant.product_id == product_id,
                ProductVariant.is_active.is_(True),
            )
            .first()
        )
        if variant is None:
            raise ResourceNotFoundError(
                "Variant not found for this product", code="variant_not_found"
            )
        color_name = variant.color_name

    _, cloth_type, garment, reason = _eligibility_for(
        db, settings, product_id, color_name, image_id
    )
    if garment is None or cloth_type is None:
        raise BusinessRuleError(
            "This product does not support virtual try-on",
            code="vton_unsupported_product",
            details={"reason": reason},
        )
    if processor_key != processor_fingerprint(settings):
        raise ConflictError(
            "Review the current photo processor before submitting a try-on",
            code="consent_required",
        )

    # Prepare and upload before acquiring a lock: the account must stay free meanwhile.
    person_bytes = await asyncio.to_thread(
        _prepare_person_photo, stream, filename, content_type
    )
    task_id = str(uuid4())
    person_object = f"vton/people/{task_id}.jpg"
    owner_id, garment_object = user.id, garment.object_name

    try:
        async with asyncio.timeout(UPLOAD_TIMEOUT_SECONDS):
            await asyncio.to_thread(
                storage.put, person_object, BytesIO(person_bytes), "image/jpeg"
            )
    except Exception as error:
        # Should the file arrive after all, the hourly clean-up finds it without a row.
        logger.exception("VTON photo could not be stored object=%s", person_object)
        raise ServiceUnavailableError(
            "Could not store your photo. Please try again in a moment.",
            code="vton_storage_unavailable",
        ) from error

    def save_submission() -> VtonTask:
        # Discard the read snapshot from authentication and eligibility. Under
        # REPEATABLE READ the first consistent read must follow the user lock.
        db.rollback()
        db.query(User.id).filter(User.id == owner_id).with_for_update().one()
        if idempotency_key:
            previous = _find_by_idempotency_key(db, user, idempotency_key)
            if previous is not None:
                db.commit()
                return previous

        stale_before = utcnow() - timedelta(
            minutes=settings.vton_stale_processing_minutes
        )
        # A long queue wait must not make a just-started generation look stale.
        db.execute(
            update(VtonTask)
            .where(
                VtonTask.user_id == owner_id,
                or_(
                    and_(
                        VtonTask.status == "queued", VtonTask.created_at < stale_before
                    ),
                    and_(
                        VtonTask.status == "processing",
                        VtonTask.started_at < stale_before,
                    ),
                ),
            )
            .values(status="failed", error_code="engine_timeout", finished_at=utcnow())
        )
        if _has_active_task(db, user):
            raise ConflictError(
                "A try-on is already in progress", code="vton_task_in_progress"
            )
        if get_quota(db, settings, user).remaining <= 0:
            raise TooManyRequestsError(
                "Daily try-on limit reached", code="vton_quota_exceeded"
            )

        now = utcnow()
        task = VtonTask(
            id=task_id,
            user_id=owner_id,
            product_id=product_id,
            variant_id=variant_id,
            cloth_type=cloth_type,
            status="queued",
            engine=ENGINE_NAME,
            person_object=person_object,
            garment_object=garment_object,
            idempotency_key=idempotency_key or None,
            consent_at=now,
            processor_key=processor_key,
            expires_at=now + timedelta(hours=settings.vton_retention_hours),
            created_at=now,
        )
        db.add(task)
        db.commit()
        return task

    try:
        # Waiting for another submission of this shopper must not block the event loop.
        # Only this thread uses the session until it returns.
        task = await run_in_threadpool(save_submission)
    except IntegrityError:
        db.rollback()
        await _delete_quietly(storage, person_object)
        if idempotency_key:
            existing = _find_by_idempotency_key(db, user, idempotency_key)
            if existing is not None:
                return await replay(existing, person_bytes)
        if _has_active_task(db, user):
            raise ConflictError(
                "A try-on is already in progress", code="vton_task_in_progress"
            ) from None
        raise
    except Exception:
        db.rollback()
        await _delete_quietly(storage, person_object)
        raise

    if task.id != task_id:
        await _delete_quietly(storage, person_object)
        return await replay(task, person_bytes)

    try:
        async with asyncio.timeout(ENQUEUE_TIMEOUT_SECONDS):
            await queue.enqueue(
                TASK_JOB_NAME,
                task.id,
                queue_name=settings.vton_queue_name,
                job_id=task.id,
            )
    except Exception:
        # The row is durable; the recovery cron re-enqueues stale queued tasks.
        logger.exception(
            "Could not enqueue VTON task; recovery will retry id=%s", task.id
        )
    return task


async def _delete_quietly(storage: ProductStorage, object_name: str | None) -> bool:
    """Best-effort delete; True when the object is gone (or there was none)."""
    if not object_name:
        return True
    try:
        await asyncio.to_thread(storage.delete, object_name)
    except Exception:
        logger.exception("VTON object cleanup failed object=%s", object_name)
        return False
    return True


def _owned_task(db: Session, user: User, task_id: str) -> VtonTask:
    task = (
        db.query(VtonTask)
        .filter(
            VtonTask.id == task_id,
            VtonTask.user_id == user.id,
            VtonTask.purged_at.is_(None),
        )
        .first()
    )
    if task is None:
        raise ResourceNotFoundError("Try-on task not found", code="vton_task_not_found")
    return task


def get_task(db: Session, user: User, task_id: str, settings: Settings) -> VtonTask:
    task = _owned_task(db, user, task_id)
    if retention_deadline(task, settings) <= utcnow():
        raise ResourceNotFoundError("Try-on task not found", code="vton_task_not_found")
    return task


def list_tasks(
    db: Session, user: User, limit: int, offset: int, settings: Settings
) -> tuple[list[VtonTask], int]:
    query = db.query(VtonTask).filter(
        VtonTask.user_id == user.id,
        VtonTask.purged_at.is_(None),
        ~expired_tasks(settings),
    )
    total = query.count()
    items = (
        query.order_by(VtonTask.created_at.desc(), VtonTask.id)
        .offset(offset)
        .limit(limit)
        .all()
    )
    return items, total


async def read_task_image(
    storage: ProductStorage, task: VtonTask, which: str
) -> ImagePayload:
    if which == "result":
        object_name, media_type = task.result_object, "image/png"
    else:
        object_name, media_type = task.person_object, "image/jpeg"
    if not object_name:
        raise ResourceNotFoundError("Image not available", code="vton_image_not_found")
    try:
        content = await asyncio.to_thread(storage.get, object_name)
    except Exception as error:
        logger.exception("VTON image read failed object=%s", object_name)
        raise ResourceNotFoundError(
            "Image not available", code="vton_image_not_found"
        ) from error
    return ImagePayload(content=content, media_type=media_type)


async def delete_task_images(
    db: Session, storage: ProductStorage, user: User, task_id: str
) -> None:
    """Erase the user's photo and result now; the row stays for quota accounting."""
    # Owners may still erase an expired photo before the cleanup job runs.
    task = _owned_task(db, user, task_id)
    if task.status == "processing":
        raise ConflictError(
            "Try-on is processing; try again shortly", code="vton_task_in_progress"
        )
    if not await purge_task(db, storage, task):
        raise ServiceUnavailableError(
            "Could not erase the photo right now; please try again",
            code="vton_erase_failed",
        )


async def purge_task(
    db: Session, storage: ProductStorage, task: VtonTask, reason: str = "cancelled"
) -> bool:
    """Delete a task's objects, then forget them. True when fully purged.

    Pointers are cleared only for objects that were really deleted, so a storage
    outage leaves the task retryable instead of orphaning a private photo.
    """
    if task.status in ACTIVE_STATUSES:
        # Conditional on the status we saw: a worker that claimed it meanwhile wins.
        moved = db.execute(
            update(VtonTask)
            .where(VtonTask.id == task.id, VtonTask.status == task.status)
            .values(status="failed", error_code=reason, finished_at=utcnow())
        )
        db.commit()
        if moved.rowcount != 1:
            db.refresh(task)
            raise ConflictError(
                "Try-on is processing; try again shortly", code="vton_task_in_progress"
            )
        db.refresh(task)
    person_gone = await _delete_quietly(storage, task.person_object)
    result_gone = await _delete_quietly(storage, task.result_object)
    if person_gone:
        task.person_object = None
    if result_gone:
        task.result_object = None
    if person_gone and result_gone:
        task.purged_at = utcnow()
    db.commit()
    return person_gone and result_gone
