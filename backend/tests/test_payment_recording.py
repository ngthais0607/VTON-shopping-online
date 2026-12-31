import pytest

from app.features.orders.model import Payment
from tests.order_helpers import make_order, stock


@pytest.mark.parametrize(
    ("method", "status", "provider"),
    [
        ("vietqr", "pending", "manual"),
        ("cod", "confirmed", "cod"),
        ("cod", "shipped", "cod"),
        ("cod", "delivered", "cod"),
    ],
)
def test_money_confirmed_by_an_admin_always_has_a_receipt(
    client, db_session, mock_admin_auth, method, status, provider
):
    order = make_order(db_session, method=method, status=status)

    answer = client.put(f"/api/v1/orders/{order.id}/status", json={"status": "paid"})

    assert answer.status_code == 200
    db_session.refresh(order)
    receipt = db_session.query(Payment).one()
    assert (receipt.status, receipt.provider) == ("paid", provider)
    assert receipt.provider_transaction_id is None
    assert receipt.amount == order.total_amount
    assert receipt.paid_at == order.paid_at is not None
    assert stock(order) == (0, 1)
