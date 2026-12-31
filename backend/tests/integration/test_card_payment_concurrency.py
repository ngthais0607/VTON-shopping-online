"""Everyone who can decide about one card payment, at the same moment, on MariaDB."""

import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import BackgroundTasks
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.errors import ApplicationError
from app.features.orders.constants import OrderStatus
from app.features.orders.model import Order
from app.features.orders.payments import (
    open_payment_page,
    order_payment,
    record_payment,
)
from app.features.orders.service import (
    cancel_customer_order,
    change_order_status,
    expire_pending_orders,
)
from app.features.users.model import User
from tests.order_helpers import (
    FakeStripe,
    PageClosed,
    make_card_order,
    make_order,
    stock,
)

pytestmark = pytest.mark.integration

ROUNDS = 15


@pytest.fixture
def sessions():
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    engine = create_engine(url, isolation_level="REPEATABLE READ")
    yield sessionmaker(bind=engine, autoflush=False)
    engine.dispose()


@pytest.fixture
def buyer_id(sessions):
    with sessions() as db:
        name = f"card-{uuid4().hex}"
        buyer = User(username=name, email=f"{name}@example.com", password_hash="unused")
        db.add(buyer)
        db.commit()
        return buyer.id


def _at_once(sessions, *jobs):
    """Run the jobs at the same moment. Each one has a snapshot from before the others."""
    start = Barrier(len(jobs))

    def run(job):
        with sessions() as db:
            db.query(Order.id).first()  # REPEATABLE READ: the snapshot begins here
            start.wait(timeout=15)
            return job(db)

    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        futures = [pool.submit(run, job) for job in jobs]
        return [future.result(timeout=30) for future in futures]


def _state(sessions, order_id):
    with sessions() as db:
        order = db.get(Order, order_id)
        return order.status, [p.status for p in order.payments], stock(order)


def test_payment_reported_by_everyone_at_once_is_recorded_once(sessions, buyer_id):
    for _ in range(ROUNDS):
        stripe, receipts = FakeStripe(), []
        with sessions() as db:
            order = make_card_order(db, stripe, user_id=buyer_id, minutes_left=-1)
            order_id, code = order.id, order.public_code
            session = stripe.pay(order)

        def shopper_returns(db, code=code, stripe=stripe, receipts=receipts):
            buyer = db.get(User, buyer_id)
            return order_payment(db, stripe, code, buyer, receipts.append)

        news, seen, _ = _at_once(
            sessions,
            lambda db: record_payment(db, session, receipts.append),
            shopper_returns,
            lambda db: expire_pending_orders(db, stripe, receipts.append),
        )

        assert news in ("success", "already_processed")
        assert (seen.payment_status, seen.checkout_url) == ("paid", None)
        assert _state(sessions, order_id) == ("paid", ["paid"], (0, 1))
        assert receipts == [order_id]


def test_wrong_amount_reported_twice_is_recorded_once(sessions):
    stripe, receipts = FakeStripe(), []
    with sessions() as db:
        order = make_card_order(db, stripe)
        order_id = order.id
        session = stripe.pay(order, amount=400_000)

    news = _at_once(
        sessions, *[lambda db: record_payment(db, session, receipts.append)] * 2
    )

    assert sorted(news) == ["already_processed", "amount_mismatch"]
    assert _state(sessions, order_id) == ("pending", ["amount_mismatch"], (1, 0))
    assert receipts == []


def test_two_requests_for_one_order_share_a_page(sessions):
    for _ in range(ROUNDS):
        stripe = FakeStripe()
        with sessions() as db:
            order_id = make_order(db).id

        def open_page(db, order_id=order_id, stripe=stripe):
            return open_payment_page(db, stripe, db.get(Order, order_id))

        first, second = _at_once(sessions, open_page, open_page)

        assert first == second
        assert _state(sessions, order_id) == ("pending", ["pending"], (1, 0))


def _race_with_payment(sessions, buyer_id, minutes_left, close):
    """The shopper pays while ``close(db, stripe, order_id, receipts)`` runs."""
    stripe, receipts = FakeStripe(), []
    with sessions() as db:
        order = make_card_order(db, stripe, user_id=buyer_id, minutes_left=minutes_left)
        order_id = order.id

    def pay(db):
        try:
            session = stripe.pay(db.get(Order, order_id))
        except PageClosed:
            return False
        record_payment(db, session, receipts.append)
        return True

    paid, closed = _at_once(
        sessions, pay, lambda db: close(db, stripe, order_id, receipts)
    )
    return paid, closed, _state(sessions, order_id), stripe.refunds, receipts, order_id


def test_overdue_order_is_either_paid_or_expired(sessions, buyer_id):
    def expire(db, stripe, order_id, receipts):
        return expire_pending_orders(db, stripe, receipts.append)

    for _ in range(ROUNDS):
        paid, _, state, refunds, receipts, order_id = _race_with_payment(
            sessions, buyer_id, -1, expire
        )
        if paid:
            assert state == ("paid", ["paid"], (0, 1))
            assert receipts == [order_id]
        else:
            assert state == ("expired", ["expired"], (0, 0))
            assert receipts == []
        assert refunds == []


def test_shopper_either_pays_or_cancels(sessions, buyer_id):
    def cancel(db, stripe, order_id, receipts):
        try:
            return cancel_customer_order(
                db,
                order_id,
                db.get(User, buyer_id),
                AsyncMock(),
                BackgroundTasks(),
                gateway=stripe,
            ).status.value
        except ApplicationError as refused:
            db.rollback()
            return refused.code

    for _ in range(ROUNDS):
        paid, answer, state, refunds, receipts, order_id = _race_with_payment(
            sessions, buyer_id, 30, cancel
        )
        if paid:
            assert answer in ("order_already_paid", "order_not_cancellable")
            assert state == ("paid", ["paid"], (0, 1))
            assert receipts == [order_id]
        else:
            assert answer == "cancelled"
            assert state == ("cancelled", ["cancelled"], (0, 0))
            assert receipts == []
        assert refunds == []


def _cancel_as_admin(db, stripe, order_id, receipts=None):
    try:
        return change_order_status(
            db,
            order_id,
            OrderStatus.CANCELLED,
            AsyncMock(),
            BackgroundTasks(),
            gateway=stripe,
        ).status.value
    except ApplicationError as refused:
        db.rollback()
        return refused.code


def test_admin_cancel_returns_a_payment_made_at_that_moment(sessions, buyer_id):
    for _ in range(ROUNDS):
        paid, answer, state, refunds, _, _ = _race_with_payment(
            sessions, buyer_id, 30, _cancel_as_admin
        )
        assert answer == "cancelled"
        assert state == ("cancelled", ["refunded" if paid else "cancelled"], (0, 0))
        assert len(refunds) == int(paid)


def test_two_admins_return_the_money_and_the_stock_once(sessions, buyer_id):
    for _ in range(ROUNDS):
        stripe = FakeStripe()
        with sessions() as db:
            order = make_card_order(db, stripe, user_id=buyer_id)
            order_id = order.id
            record_payment(db, stripe.pay(order), lambda _: None)

        def cancel(db, stripe=stripe, order_id=order_id):
            return _cancel_as_admin(db, stripe, order_id)

        answers = _at_once(sessions, cancel, cancel)

        assert sorted(answers) == ["cancelled", "invalid_order_transition"]
        assert _state(sessions, order_id) == ("cancelled", ["refunded"], (0, 0))
        assert len(stripe.refunds) == 1
