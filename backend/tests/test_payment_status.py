"""What the shop says about the money of an order."""

import pytest

from app.features.orders.model import Payment
from tests.order_helpers import make_order


@pytest.mark.parametrize(
    ("order_status", "payment", "shown"),
    [
        ("pending", "pending", "pending"),
        ("paid", "paid", "paid"),
        ("expired", "expired", "expired"),
        ("cancelled", "cancelled", "cancelled"),
        ("cancelled", "refunded", "refunded"),
    ],
)
def test_every_page_tells_the_same_state_of_a_card_payment(
    client, db_session, mock_admin_auth, mock_user_auth, order_status, payment, shown
):
    order = make_order(db_session, status=order_status, user_id=mock_user_auth.id)
    order.payments = [
        Payment(provider="stripe", amount=order.total_amount, status=payment)
    ]
    if payment == "refunded":
        order.paid_at = order.created_at
    db_session.commit()

    detail = client.get(f"/api/v1/orders/{order.id}").json()
    tracking = client.get(f"/api/v1/orders/track/{order.public_code}").json()
    recent = client.get("/api/v1/dashboard/recent-orders").json()[0]

    assert detail["payment_status"] == shown
    assert tracking["payment_status"] == shown
    assert recent["payment_status"] == shown


def test_refunded_order_brings_no_revenue(client, db_session, mock_admin_auth):
    order = make_order(db_session, status="cancelled")
    order.paid_at = order.created_at
    order.payments = [Payment(provider="stripe", amount=500_000, status="refunded")]
    db_session.commit()

    assert client.get("/api/v1/dashboard/metrics").json()["revenue"] == 0
