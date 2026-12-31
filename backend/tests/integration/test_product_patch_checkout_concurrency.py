"""MariaDB gate for product PATCH racing the cart's final unit."""

import os
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import BackgroundTasks
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.features.orders.schemas import CheckoutCommand
from app.features.orders.service import ProductNotFoundError, checkout_cart
from app.features.products.model import Product
from app.features.products.schemas import ProductPatch
from app.features.products.service import update_product
from app.features.products.variant_model import ProductVariant
from app.features.users.model import User
from tests.order_helpers import FakeStripe

pytestmark = pytest.mark.integration


def test_product_patch_serializes_with_checkout():
    database_url = os.getenv("TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("TEST_DATABASE_URL is required")

    engine = create_engine(database_url, pool_pre_ping=True)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    suffix = uuid4().hex
    with sessions() as setup:
        user = User(
            username=f"patch-{suffix}",
            email=f"patch-{suffix}@example.com",
            password_hash="unused",
        )
        product = Product(
            name=f"Patch race {suffix}",
            slug=f"patch-race-{suffix}",
            price=10,
            currency="VND",
            is_active=True,
        )
        setup.add_all([user, product])
        setup.flush()

        variant = ProductVariant(
            product_id=product.id,
            sku=f"PATCH-{suffix}",
            size="M",
            color_name="Black",
            stock_quantity=1,
            reserved_quantity=0,
            sold_quantity=0,
            is_active=True,
        )
        setup.add(variant)
        setup.commit()
        user_id, product_id, variant_id = user.id, product.id, variant.id

    patch_locked = Event()
    checkout_reading = Event()

    def patch():
        with sessions() as session:

            def hold_after_lock(
                _conn, _cursor, statement, _parameters, _context, _executemany
            ):
                if "FOR UPDATE" in statement.upper() and (
                    "products" in statement.lower()
                    or "product_variants" in statement.lower()
                ):
                    patch_locked.set()
                    assert checkout_reading.wait(10), (
                        "checkout did not reach product read"
                    )

            event.listen(session.bind, "after_cursor_execute", hold_after_lock)
            try:
                update_product(
                    session,
                    product_id,
                    ProductPatch(name="Updated Concurrently", is_active=False),
                )
            finally:
                event.remove(session.bind, "after_cursor_execute", hold_after_lock)

    def checkout():
        assert patch_locked.wait(10), "PATCH did not acquire its product lock"
        with sessions() as session:
            user = session.get(User, user_id)
            command = CheckoutCommand(
                items=[{"variant_id": variant_id, "quantity": 1}],
                customer_name="Buyer",
                customer_phone="0912345678",
                shipping_address="123 Checkout Street",
                payment_method="stripe",
            )

            def signal_read(state):
                if state.is_select and (
                    state.bind_mapper.class_ is Product
                    or state.bind_mapper.class_ is ProductVariant
                ):
                    checkout_reading.set()

            event.listen(session, "do_orm_execute", signal_read)
            try:
                with pytest.raises(ProductNotFoundError):
                    checkout_cart(
                        session,
                        user,
                        command,
                        AsyncMock(),
                        background_tasks=BackgroundTasks(),
                        gateway=FakeStripe(),
                    )
            finally:
                event.remove(session, "do_orm_execute", signal_read)

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            patch_future = executor.submit(patch)
            checkout_future = executor.submit(checkout)
            patch_future.result(timeout=20)
            checkout_future.result(timeout=20)
        with sessions() as verify:
            current_v = verify.get(ProductVariant, variant_id)
            assert (current_v.stock_quantity, current_v.reserved_quantity) == (1, 0)
            assert verify.get(Product, product_id).is_active is False
    finally:
        engine.dispose()
