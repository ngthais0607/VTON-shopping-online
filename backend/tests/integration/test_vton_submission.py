"""Concurrent submissions on the API's single event loop, with real row locks."""

import asyncio
import os
import time
from io import BytesIO
from threading import Event
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from PIL import Image
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.features.products.model import Product
from app.features.users.model import User
from app.features.vton import service
from app.features.vton.model import VtonTask

pytestmark = pytest.mark.integration


@pytest.fixture
def shop(monkeypatch):
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    engine = create_engine(url, isolation_level="REPEATABLE READ")
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    settings = get_settings()
    garment = SimpleNamespace(object_name="products/test.png")
    monkeypatch.setattr(
        service, "_eligibility_for", lambda *args: (None, "upper", garment, None)
    )
    photo = BytesIO()
    Image.new("RGB", (300, 400)).save(photo, "PNG")
    key = uuid4().hex

    async def submit(storage, queue):
        with sessions() as db:
            db.execute(text("SET SESSION innodb_lock_wait_timeout=2"))
            task = await service.create_task(
                db,
                storage,
                queue,
                settings,
                db.get(User, owner_id),
                product_id=product_id,
                variant_id=None,
                stream=BytesIO(photo.getvalue()),
                filename="input.png",
                content_type="image/png",
                consent=True,
                processor_key=service.processor_fingerprint(settings),
                idempotency_key=key,
            )
            return task.id

    with sessions.begin() as db:
        owner = User(username=key, email=f"{key}@example.com", password_hash="unused")
        product = Product(name=key, slug=key, price=100, currency="VND")
        db.add_all([owner, product])
        db.flush()
        owner_id, product_id = owner.id, product.id
    yield SimpleNamespace(sessions=sessions, owner_id=owner_id, submit=submit)
    engine.dispose()


@pytest.mark.asyncio
async def test_concurrent_replay_does_not_block_upload_or_double_charge(shop):
    queue = AsyncMock()
    started = Event()
    images = {}

    def slow_put(name, stream, content_type):
        started.set()
        time.sleep(0.35)
        images[name] = stream.read()

    storage = SimpleNamespace(put=slow_put, get=images.__getitem__, delete=images.pop)

    first = asyncio.create_task(shop.submit(storage, queue))
    assert await asyncio.to_thread(started.wait, 5)
    results = await asyncio.gather(
        first, shop.submit(storage, queue), return_exceptions=True
    )
    assert isinstance(results[0], str) and results[0] == results[1], results
    queue.enqueue.assert_awaited_once()
    assert len(images) == 1
    with shop.sessions() as db:
        assert db.query(VtonTask).filter_by(user_id=shop.owner_id).count() == 1


@pytest.mark.asyncio
async def test_the_account_stays_free_while_the_photo_is_uploading(shop):
    locked = []

    def put(name, stream, content_type):
        # What a checkout of the same shopper needs at this moment.
        with shop.sessions() as other:
            account = other.query(User.id).filter(User.id == shop.owner_id)
            locked.append(account.with_for_update(nowait=True).one())

    storage = SimpleNamespace(put=put)
    assert await shop.submit(storage, AsyncMock())
    assert locked == [(shop.owner_id,)]
