"""VTON job logic. Pure functions of (db, storage, engine) so they are testable."""

import asyncio
import logging
from datetime import timedelta
from io import BytesIO

from PIL import Image
from sqlalchemy import case, or_, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import ConflictError
from app.features.products.model import ProductImage
from app.features.vton import service
from app.features.vton.mapping import garment_photo_type
from app.features.vton.model import VtonTask
from app.integrations.storage import ProductStorage
from app.integrations.vton_engine import ENGINE_NAME, VtonEngine, VtonEngineError

logger = logging.getLogger(__name__)

# Queued tasks older than this had their enqueue lost; the recovery cron re-sends.
REQUEUE_AFTER_SECONDS = 30
# Shopper photos and results. "vton/cache/" holds demo pictures and is kept.
PRIVATE_PREFIXES = ("vton/people/", "vton/results/")


def _transition(db: Session, task_id: str, claim_attempt: int, **values) -> bool:
    """A recovered job may be processing again under a different attempt."""
    result = db.execute(
        update(VtonTask)
        .where(
            VtonTask.id == task_id,
            VtonTask.status == "processing",
            VtonTask.attempts == claim_attempt,
            VtonTask.purged_at.is_(None),
        )
        .values(**values)
    )
    db.commit()
    return result.rowcount == 1


def _fail(db: Session, task_id: str, attempts: int, code: str) -> str:
    changed = _transition(
        db,
        task_id,
        attempts,
        status="failed",
        error_code=code,
        finished_at=service.utcnow(),
    )
    return "failed" if changed else "skipped"


def _retry_or_fail(
    db: Session,
    task_id: str,
    code: str,
    *,
    retryable: bool,
    waiting: bool,
    attempts: int,
    settings: Settings,
) -> str:
    if retryable and (waiting or attempts < settings.vton_max_attempts):
        changed = _transition(
            db,
            task_id,
            attempts,
            status="queued",
            error_code=code,
            attempts=attempts - 1 if waiting else attempts,
        )
        if not changed:
            return "skipped"
        logger.warning("VTON retryable failure task=%s code=%s", task_id, code)
        return "requeued"
    outcome = _fail(db, task_id, attempts, code)
    if outcome == "failed":
        logger.warning("VTON failed task=%s code=%s", task_id, code)
    return outcome


def _retire_unsafe_requests(
    db: Session, settings: Settings, task_id: str | None = None
) -> None:
    """Apply the same policy to jobs already in Redis and to lost jobs."""
    expired = service.expired_tasks(settings)
    invalid = or_(
        VtonTask.engine != ENGINE_NAME,
        VtonTask.processor_key.is_(None),
        VtonTask.processor_key != service.processor_fingerprint(settings),
    )
    statement = update(VtonTask).where(VtonTask.status == "queued")
    if task_id is not None:
        statement = statement.where(VtonTask.id == task_id)
    if settings.vton_enabled:
        statement = statement.where(or_(expired, invalid))
    db.execute(
        statement.values(
            status="failed",
            finished_at=service.utcnow(),
            error_code=case(
                (expired, "expired"),
                (invalid, "consent_required"),
                else_="vton_disabled",
            ),
        )
    )


def _claim(db: Session, task_id: str, settings: Settings) -> VtonTask | None:
    """Atomically move queued -> processing so duplicate jobs cannot both run."""
    _retire_unsafe_requests(db, settings, task_id)
    result = db.execute(
        update(VtonTask)
        .where(
            VtonTask.id == task_id,
            VtonTask.status == "queued",
            VtonTask.purged_at.is_(None),
        )
        .values(
            status="processing",
            started_at=service.utcnow(),
            attempts=VtonTask.attempts + 1,
            error_code=None,
        )
    )
    db.commit()
    if result.rowcount != 1:
        return None
    db.expire_all()
    return db.get(VtonTask, task_id)


def _expired(created_at, settings: Settings) -> bool:
    age = service.utcnow() - created_at
    return age > timedelta(minutes=settings.vton_stale_processing_minutes)


async def process_vton_task(
    db: Session,
    storage: ProductStorage,
    engine: VtonEngine,
    settings: Settings,
    task_id: str,
) -> str:
    """Run one task. Returns succeeded | failed | requeued | skipped."""
    task = _claim(db, task_id, settings)
    if task is None:
        return "skipped"
    attempts = task.attempts
    try:
        return await _run_claimed(db, storage, engine, settings, task)
    except asyncio.CancelledError:
        # The worker is stopping (or the job hit ARQ's time limit): nobody else will
        # finish this attempt. Left in "processing", the task would block its shopper
        # until the stale threshold.
        _retry_or_fail(
            db,
            task_id,
            "worker_stopped",
            retryable=True,
            waiting=False,
            attempts=attempts,
            settings=settings,
        )
        raise


async def _run_claimed(
    db: Session,
    storage: ProductStorage,
    engine: VtonEngine,
    settings: Settings,
    task: VtonTask,
) -> str:
    task_id = task.id
    if task.engine != engine.name:
        return _fail(db, task_id, task.attempts, "consent_required")
    person_object, garment_object = task.person_object, task.garment_object
    cloth_type, attempts = task.cloth_type, task.attempts
    photo_type = garment_photo_type(
        db.query(ProductImage.kind)
        .filter(
            ProductImage.product_id == task.product_id,
            ProductImage.object_name == garment_object,
        )
        .limit(1)
        .scalar()
    )
    created_at = task.created_at
    deadline = service.retention_deadline(task, settings)
    # Do not hold a database connection during storage reads or inference.
    db.commit()

    if not person_object:
        return _fail(db, task_id, attempts, "person_image_missing")
    try:
        person = await asyncio.to_thread(storage.get, person_object)
    except Exception:
        logger.exception("VTON person photo unreadable task=%s", task_id)
        return _fail(db, task_id, attempts, "person_image_missing")
    try:
        garment = await asyncio.to_thread(storage.get, garment_object)
    except Exception:
        logger.exception("VTON garment unreadable task=%s", task_id)
        return _fail(db, task_id, attempts, "garment_unavailable")

    # A photo may reach the end of its lifetime during the two storage reads.
    remaining = (deadline - service.utcnow()).total_seconds()
    if remaining <= 0:
        return _fail(db, task_id, attempts, "expired")
    # A cache lookup or image conversion may still be waiting when consent
    # expires. Cancel that work before the next upload or polling request.
    processing_window = asyncio.timeout(remaining)
    try:
        async with processing_window:
            output = await engine.run(person, garment, cloth_type, photo_type)
    except VtonEngineError as error:
        # A service that is still starting (first run downloads model weights) is
        # not a failed attempt: wait for it, bounded by the stale threshold.
        waiting = error.code == "engine_unavailable" and not _expired(
            created_at, settings
        )
        return _retry_or_fail(
            db,
            task_id,
            error.code,
            retryable=error.retryable,
            waiting=waiting,
            attempts=attempts,
            settings=settings,
        )
    except Exception:
        if processing_window.expired():
            return _fail(db, task_id, attempts, "expired")
        # Unknown engine crash: retry like any engine error, bounded by attempts.
        logger.exception("VTON unexpected failure task=%s", task_id)
        return _retry_or_fail(
            db,
            task_id,
            "internal_error",
            retryable=True,
            waiting=False,
            attempts=attempts,
            settings=settings,
        )

    if deadline <= service.utcnow():
        return _fail(db, task_id, attempts, "expired")
    try:
        with Image.open(BytesIO(output)) as probe:
            probe.verify()
    except Exception:
        logger.exception("VTON engine returned an unreadable image task=%s", task_id)
        return _fail(db, task_id, attempts, "internal_error")

    saving = asyncio.ensure_future(
        _save_result(db, storage, settings, task_id, attempts, output)
    )
    try:
        return await asyncio.shield(saving)
    except asyncio.CancelledError:
        # Storing takes a moment; drawing again would cost another GPU run and leave
        # this file behind without a row that points to it.
        return await saving


async def _save_result(
    db: Session,
    storage: ProductStorage,
    settings: Settings,
    task_id: str,
    attempts: int,
    output: bytes,
) -> str:
    # A late worker may still upload and then delete its own result. It must
    # never overwrite or remove the recovering worker's object.
    result_object = f"vton/results/{task_id}-{attempts}.png"
    try:
        await asyncio.to_thread(
            storage.put, result_object, BytesIO(output), "image/png"
        )
    except Exception:
        # Storage hiccups are transient: retry instead of failing for good.
        logger.exception("VTON result upload failed task=%s", task_id)
        return _retry_or_fail(
            db,
            task_id,
            "engine_error",
            retryable=True,
            waiting=False,
            attempts=attempts,
            settings=settings,
        )

    done = _transition(
        db,
        task_id,
        attempts,
        status="succeeded",
        result_object=result_object,
        error_code=None,
        finished_at=service.utcnow(),
    )
    if not done:
        # Erased or cancelled while the engine ran: never resurrect it.
        await service._delete_quietly(storage, result_object)
        return "skipped"
    return "succeeded"


def recover_vton_tasks(db: Session, settings: Settings) -> list[str]:
    """Fail tasks stuck in processing and return ids that need (re-)enqueueing."""
    now = service.utcnow()
    stale = now - timedelta(minutes=settings.vton_stale_processing_minutes)
    for task in (
        db.query(VtonTask)
        .filter(VtonTask.status == "processing", VtonTask.started_at < stale)
        .with_for_update()
        .all()
    ):
        if task.attempts >= settings.vton_max_attempts:
            task.status = "failed"
            task.error_code = "engine_timeout"
            task.finished_at = now
        else:
            task.status = "queued"
    db.flush()
    _retire_unsafe_requests(db, settings)
    db.commit()

    cutoff = now - timedelta(seconds=REQUEUE_AFTER_SECONDS)
    if not settings.vton_enabled:
        return []
    return [
        row[0]
        for row in db.query(VtonTask.id)
        .filter(
            VtonTask.status == "queued",
            VtonTask.purged_at.is_(None),
            VtonTask.engine == ENGINE_NAME,
            VtonTask.processor_key == service.processor_fingerprint(settings),
            ~service.expired_tasks(settings),
            VtonTask.created_at < cutoff,
        )
        .all()
    ]


async def purge_expired_vton_data(
    db: Session, storage: ProductStorage, settings: Settings
) -> int:
    """Delete photos/results older than the retention window (rows are kept).

    Tasks that never finished (stuck queued/processing) are retired and purged
    too, and a task whose deletion failed is retried on the next run.
    """
    tasks = (
        db.query(VtonTask)
        .filter(VtonTask.purged_at.is_(None), service.expired_tasks(settings))
        .order_by(VtonTask.created_at)
        .limit(200)
        .all()
    )
    purged = 0
    for task in tasks:
        try:
            if await service.purge_task(db, storage, task, reason="expired"):
                purged += 1
        except ConflictError:  # claimed by a worker a moment ago; next run
            continue

    # A process killed between storing a file and saving its row leaves a private
    # file that no row points to. Rows this old have expired: nothing live matches.
    cutoff = service.utcnow() - timedelta(hours=settings.vton_retention_hours)
    for prefix in PRIVATE_PREFIXES:
        for object_name in await asyncio.to_thread(storage.list_older, prefix, cutoff):
            if await service._delete_quietly(storage, object_name):
                logger.warning("VTON deleted a private file without a row")
    return purged
