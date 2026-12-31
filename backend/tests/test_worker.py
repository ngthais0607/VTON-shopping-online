import copy
import logging
import threading
import unittest.mock
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from arq.worker import Worker

from app import vton_worker, worker
from app.features.orders.model import Order
from app.features.users.model import User
from app.worker import (
    cron_expire_pending_orders,
    send_order_confirmation_email_task,
    send_payment_received_email_task,
    send_welcome_email_task,
)
from tests.factories import make_product
from tests.order_helpers import make_card_order


@pytest.mark.anyio
async def test_worker_closes_and_rolls_back_session_when_job_fails(monkeypatch):
    from unittest.mock import AsyncMock, Mock

    session = Mock()
    job = AsyncMock(side_effect=RuntimeError("delivery failed"))
    monkeypatch.setattr("app.worker.SessionLocal", lambda: session)
    monkeypatch.setattr("app.worker.send_welcome_email", job, raising=False)

    with pytest.raises(RuntimeError, match="delivery failed"):
        await send_welcome_email_task({}, 7)

    job.assert_awaited_once()
    session.rollback.assert_called_once()
    session.close.assert_called_once()


@pytest.mark.anyio
async def test_send_order_confirmation_email_task(db_session):
    # Setup test product, user, and order in test DB
    product = make_product(
        db_session, name="Test Watch", price=100.0, stock_quantity=10
    )
    db_session.commit()

    user = User(
        username="worker_user1",
        email="worker1@example.com",
        password_hash="hashedpassword123",
        role="customer",
        first_name="Worker",
        last_name="User",
    )
    db_session.add(user)
    db_session.commit()

    order = Order(
        user_id=user.id,
        product_id=product.id,
        product_name=product.name,
        unit_price=100.0,
        quantity=1,
        total_amount=100.0,
        currency="USD",
        status="pending",
        customer_name="Worker User",
        customer_phone="0123456789",
        shipping_address="123 Worker Street",
        payment_method="stripe",
    )
    db_session.add(order)
    db_session.commit()

    mock_send = AsyncMock()
    with (
        unittest.mock.patch("app.worker.SessionLocal", return_value=db_session),
        unittest.mock.patch(
            "app.worker.SmtpEmailSender", return_value=SimpleNamespace(send=mock_send)
        ),
    ):
        await send_order_confirmation_email_task({}, order.id)
        mock_send.assert_awaited_once()
        _, kwargs = mock_send.call_args
        assert "Order confirmation" in kwargs["subject"]
        assert kwargs["recipient"] == "worker1@example.com"


@pytest.mark.anyio
async def test_send_payment_received_email_task(db_session):
    product = make_product(
        db_session, name="Paid Watch", price=250.0, stock_quantity=10
    )
    db_session.commit()

    user = User(
        username="worker_user2",
        email="worker2@example.com",
        password_hash="hashedpassword123",
        role="customer",
        first_name="Paid",
        last_name="User",
    )
    db_session.add(user)
    db_session.commit()

    order = Order(
        user_id=user.id,
        product_id=product.id,
        product_name=product.name,
        unit_price=250.0,
        quantity=2,
        total_amount=500.0,
        currency="USD",
        status="paid",
        customer_name="Paid User",
        customer_phone="0123456789",
        shipping_address="123 Paid Street",
        payment_method="stripe",
    )
    db_session.add(order)
    db_session.commit()

    mock_send = AsyncMock()
    with (
        unittest.mock.patch("app.worker.SessionLocal", return_value=db_session),
        unittest.mock.patch(
            "app.worker.SmtpEmailSender", return_value=SimpleNamespace(send=mock_send)
        ),
    ):
        await send_payment_received_email_task({}, order.id)
        mock_send.assert_awaited_once()
        _, kwargs = mock_send.call_args
        assert "Payment received" in kwargs["subject"]
        assert kwargs["recipient"] == "worker2@example.com"


@pytest.mark.anyio
async def test_send_welcome_email_task(db_session):
    user = User(
        username="worker_user3",
        email="worker3@example.com",
        password_hash="hashedpassword123",
        role="customer",
        first_name="Welcome",
        last_name="User",
    )
    db_session.add(user)
    db_session.commit()

    mock_send = AsyncMock()
    with (
        unittest.mock.patch("app.worker.SessionLocal", return_value=db_session),
        unittest.mock.patch(
            "app.worker.SmtpEmailSender", return_value=SimpleNamespace(send=mock_send)
        ),
    ):
        await send_welcome_email_task({}, user.id)
        mock_send.assert_awaited_once()
        _, kwargs = mock_send.call_args
        assert "Welcome" in kwargs["subject"]
        assert kwargs["recipient"] == "worker3@example.com"


@pytest.mark.anyio
@pytest.mark.parametrize("module", [worker, vton_worker])
async def test_runs_missed_while_the_machine_slept_are_not_replayed(module):
    """After a 58-hour sleep ARQ queued 7,000 missed runs, one per poll, and
    shoppers' try-ons waited behind them."""
    woke_up = datetime.now(timezone.utc)
    jobs = [copy.copy(job) for job in module.WorkerSettings.cron_jobs]
    for job in jobs:
        job.next_run = woke_up - timedelta(hours=58)
    enqueue = AsyncMock()
    sleeper = SimpleNamespace(
        cron_jobs=jobs,
        pool=SimpleNamespace(enqueue_job=enqueue),
        queue_name="queue",
        timezone=timezone.utc,
    )

    for _ in range(10):
        await Worker.run_cron(sleeper, woke_up, delay=0)

    queued = [call.args[0] for call in enqueue.await_args_list]
    assert sorted(queued) == sorted(job.name for job in jobs)


@pytest.fixture
def expiry_job(monkeypatch, db_session, fake_stripe):
    monkeypatch.setattr(worker, "SessionLocal", lambda: db_session)
    monkeypatch.setattr(worker, "StripeGateway", lambda settings: fake_stripe)


@pytest.mark.anyio
async def test_expiration_cron_releases_overdue_orders(
    db_session, fake_stripe, expiry_job
):
    order = make_card_order(db_session, fake_stripe, minutes_left=-1)
    order_id = order.id

    await cron_expire_pending_orders({})

    assert db_session.get(Order, order_id).status == "expired"


@pytest.mark.anyio
async def test_expiration_cron_sends_the_receipt_of_a_payment_it_finds(
    db_session, fake_stripe, expiry_job
):
    order = make_card_order(db_session, fake_stripe, minutes_left=-1)
    order_id = order.id
    fake_stripe.pay(order)
    redis = SimpleNamespace(enqueue_job=AsyncMock())

    await cron_expire_pending_orders({"redis": redis})
    await cron_expire_pending_orders({"redis": redis})

    redis.enqueue_job.assert_awaited_once_with(
        "send_payment_received_email_task", order_id
    )


@pytest.mark.anyio
async def test_receipt_is_sent_even_when_the_run_breaks_off(monkeypatch, expiry_job):
    def database_goes_away(db, gateway, on_paid):
        on_paid(7)
        raise RuntimeError("connection lost")

    monkeypatch.setattr(worker, "expire_pending_orders", database_goes_away)
    redis = SimpleNamespace(enqueue_job=AsyncMock())

    with pytest.raises(RuntimeError, match="connection lost"):
        await cron_expire_pending_orders({"redis": redis})

    redis.enqueue_job.assert_awaited_once_with("send_payment_received_email_task", 7)


@pytest.mark.anyio
async def test_emails_do_not_wait_while_the_cron_asks_stripe(monkeypatch, expiry_job):
    # Everything on the event loop waits for each other, and Stripe may take long.
    seen = []

    def expire(db, gateway, on_paid):
        seen.append(threading.current_thread())
        return 0

    monkeypatch.setattr(worker, "expire_pending_orders", expire)
    await cron_expire_pending_orders({})
    assert seen and seen[0] is not threading.main_thread()


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("expired", "expected"),
    [(0, []), (2, ["Expired pending orders count=2"])],
)
async def test_expiration_cron_logs_only_when_it_changed_something(
    monkeypatch, expiry_job, caplog, expired, expected
):
    # It runs every minute: a line per empty run would bury everything else.
    monkeypatch.setattr(worker, "expire_pending_orders", lambda *args: expired)
    with caplog.at_level(logging.INFO, logger="app.worker"):
        await cron_expire_pending_orders({})

    messages = [r.getMessage() for r in caplog.records if r.name == "app.worker"]
    assert messages == expected
