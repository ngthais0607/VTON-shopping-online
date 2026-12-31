"""Checkouts of one buyer at the same moment: the last unpaid slot, and repeats."""

import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import BackgroundTasks
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.core.errors import TooManyRequestsError
from app.features.orders.model import Order
from app.features.orders.schemas import CheckoutCommand
from app.features.orders.service import MAX_OPEN_PENDING_ORDERS, checkout_cart
from app.features.products.model import Product
from app.features.products.variant_model import ProductVariant
from app.features.users.model import User
from tests.order_helpers import FakeStripe

pytestmark = pytest.mark.integration


@pytest.fixture
def pending_cart():
    database_url = os.getenv("TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("TEST_DATABASE_URL is required")

    engine = create_engine(database_url, isolation_level="REPEATABLE READ")
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    suffix = uuid4().hex
    try:
        with sessions.begin() as db:
            buyer = User(
                username=f"limit-{suffix}",
                email=f"limit-{suffix}@example.com",
                password_hash="unused",
                role="customer",
            )
            variants = [
                ProductVariant(
                    product=Product(
                        name=f"Pending {i} {suffix}",
                        slug=f"pending-{i}-{suffix}",
                        price=100_000,
                        currency="VND",
                        is_active=True,
                    ),
                    sku=f"PENDING-{i}-{suffix}",
                    stock_quantity=MAX_OPEN_PENDING_ORDERS + 1,
                    is_active=True,
                )
                for i in range(2)
            ]
            other = User(
                username=f"other-{suffix}",
                email=f"other-{suffix}@example.com",
                password_hash="unused",
                role="customer",
            )
            db.add_all([buyer, other, *variants])
        buyer_ids = [buyer.id, other.id]
        try:
            yield sessions, buyer_ids, [v.id for v in variants]
        finally:
            with sessions.begin() as db:
                for order in db.query(Order).filter(Order.user_id.in_(buyer_ids)).all():
                    db.delete(order)
                db.flush()
                for variant in variants:
                    db.delete(db.get(Product, variant.product_id))
                for uid in buyer_ids:
                    db.delete(db.get(User, uid))
    finally:
        engine.dispose()


def place(db, buyer, variant_id):
    command = CheckoutCommand(
        items=[{"variant_id": variant_id, "quantity": 1}],
        customer_name="Pending Buyer",
        customer_phone="0912345678",
        shipping_address="123 Checkout Street",
        payment_method="stripe",
    )
    checkout_cart(
        db, buyer, command, AsyncMock(), BackgroundTasks(), gateway=FakeStripe()
    )


def test_different_buyers_can_insert_their_first_pending_orders_together(pending_cart):
    sessions, buyer_ids, variant_ids = pending_cart
    ready = Barrier(2)

    def insert(user_id, variant_id):
        with sessions() as db:

            @event.listens_for(db, "before_flush")
            def wait_for_both_carts(session, *_):
                if any(isinstance(row, Order) for row in session.new):
                    ready.wait(timeout=15)

            place(db, db.get(User, user_id), variant_id)

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(insert, buyer_ids, variant_ids))
    with sessions() as db:
        for uid in buyer_ids:
            assert db.query(Order).filter_by(user_id=uid, status="pending").count() == 1


@pytest.mark.parametrize("method", ["cod", "stripe"])
def test_concurrent_checkout_retries_create_one_order(pending_cart, method):
    sessions, buyer_ids, variant_ids = pending_cart
    user_id, variant_id = buyer_ids[0], variant_ids[0]
    ready = Barrier(2)
    stripe = FakeStripe()
    command = CheckoutCommand(
        items=[{"variant_id": variant_id, "quantity": 1}],
        customer_name="Retry Buyer",
        customer_phone="0912345678",
        shipping_address="123 Checkout Street",
        payment_method=method,
    )

    def retry():
        with sessions() as db:
            buyer = db.get(User, user_id)
            # Start both REPEATABLE READ snapshots before the first commit.
            assert db.query(Order).filter_by(user_id=user_id).count() == 0
            ready.wait(timeout=15)
            tasks = BackgroundTasks()
            result = checkout_cart(
                db,
                buyer,
                command,
                AsyncMock(),
                tasks,
                gateway=stripe,
                idempotency_key="same-key",
            )
            return result.orders[0].id, result.checkout_url, bool(tasks.tasks)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(retry) for _ in range(2)]
        outcomes = [f.result(timeout=30) for f in futures]
    # The same order, and for a card the same payment page.
    assert outcomes[0][:2] == outcomes[1][:2]
    assert bool(outcomes[0][1]) == (method == "stripe")
    assert sum(scheduled for _, _, scheduled in outcomes) == 1
    with sessions() as db:
        order = db.query(Order).filter_by(user_id=user_id).one()
        assert order.id == outcomes[0][0]
        assert len(order.payments) == int(method == "stripe")
        assert db.get(ProductVariant, variant_id).reserved_quantity == 1


def test_concurrent_card_checkouts_share_one_remaining_slot(pending_cart):
    sessions, buyer_ids, variant_ids = pending_cart
    user_id = buyer_ids[0]
    barrier = Barrier(2)
    initial = MAX_OPEN_PENDING_ORDERS - 1

    def pending_count(db):
        return db.query(Order).filter_by(user_id=user_id, status="pending").count()

    with sessions() as db:
        buyer = db.get(User, user_id)
        for _ in range(initial):
            place(db, buyer, variant_ids[0])

    def compete(variant_id):
        with sessions() as db:
            buyer = db.get(User, user_id)
            # Both requests have the same snapshot before acquiring any locks.
            assert pending_count(db) == initial
            barrier.wait(timeout=15)
            try:
                place(db, buyer, variant_id)
            except TooManyRequestsError as exc:
                assert exc.code == "too_many_pending_orders"
                return "limited"
            return "created"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(compete, variant_ids))

    assert sorted(outcomes) == ["created", "limited"]
    with sessions() as db:
        assert pending_count(db) == MAX_OPEN_PENDING_ORDERS
        variants = [db.get(ProductVariant, vid) for vid in variant_ids]
        assert sum(v.reserved_quantity for v in variants) == MAX_OPEN_PENDING_ORDERS
        assert all(v.sold_quantity == 0 for v in variants)
