"""The job that releases the stock held by unpaid VietQR orders."""

from datetime import datetime, timedelta, timezone

import pytest

from app.features.orders.model import Order, OrderItem
from app.features.orders.service import expire_pending_orders
from tests.factories import make_product


def _overdue_orders(db_session, count=1, *, reserved):
    """Orders of one unit each that share one variant holding `reserved` units."""
    product = make_product(
        db_session, name="Overdue", stock_quantity=100, reserved_quantity=reserved
    )
    variant = product.variants[0]
    orders = [
        Order(
            total_amount=100,
            currency="VND",
            status="pending",
            payment_method="vietqr",
            customer_name="Buyer",
            customer_phone="0912345678",
            shipping_address="Hanoi",
            expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
            items=[
                OrderItem(
                    product_id=product.id,
                    product_name=product.name,
                    variant_id=variant.id,
                    sku=variant.sku,
                    size=variant.size,
                    color_name=variant.color_name,
                    unit_price=100,
                    quantity=1,
                    subtotal=100,
                )
            ],
        )
        for _ in range(count)
    ]
    db_session.add_all(orders)
    db_session.commit()
    return variant, orders


@pytest.mark.parametrize("broken_first", [True, False])
def test_one_broken_order_does_not_stop_the_others(db_session, caplog, broken_first):
    # The broken order holds no stock although it should: expiring it is refused.
    if broken_first:
        _, [broken] = _overdue_orders(db_session, reserved=0)
        variant, [healthy] = _overdue_orders(db_session, reserved=1)
    else:
        variant, [healthy] = _overdue_orders(db_session, reserved=1)
        _, [broken] = _overdue_orders(db_session, reserved=0)

    assert expire_pending_orders(db_session) == 1

    for row in (healthy, broken, variant):
        db_session.refresh(row)
    assert healthy.status == "expired"
    assert variant.reserved_quantity == 0
    assert broken.status == "pending"
    errors = [r.getMessage() for r in caplog.records if r.levelname == "ERROR"]
    assert errors == [f"Could not expire order id={broken.id}"]


def test_a_backlog_is_cleared_in_one_run(db_session):
    # For example after the worker was down: nothing may wait behind a fixed batch.
    variant, _ = _overdue_orders(db_session, count=60, reserved=60)

    assert expire_pending_orders(db_session) == 60

    db_session.refresh(variant)
    assert variant.reserved_quantity == 0
