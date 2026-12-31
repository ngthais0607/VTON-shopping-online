import pytest

from app.features.orders import domain
from app.features.orders.constants import OrderPaymentMethod, OrderStatus
from tests.order_helpers import make_order, stock


@pytest.mark.parametrize("method", list(OrderPaymentMethod))
@pytest.mark.parametrize("status", list(OrderStatus))
def test_customer_cancel_api_matches_domain_policy(
    client, db_session, mock_user_auth, method, status
):
    order = make_order(
        db_session, method=method.value, status=status.value, user_id=mock_user_auth.id
    )
    before = stock(order)
    allowed = status in domain.CUSTOMER_CANCELLABLE[method]
    # Assert the intended default policy independently of the constant.
    assert allowed == (
        (method.value, status.value)
        in {("stripe", "pending"), ("vietqr", "pending"), ("cod", "confirmed")}
    )
    response = client.post(f"/api/v1/orders/{order.id}/cancel")
    assert response.status_code == (200 if allowed else 400), response.json()
    if allowed:
        assert response.json()["status"] == "cancelled"
        assert stock(order) == (0, 0)
    else:
        assert response.json()["code"] == "order_not_cancellable"
        assert stock(order) == before


def test_customer_cancel_consumes_the_domain_policy(
    client, db_session, mock_user_auth, monkeypatch
):
    # A policy edit must reach the service without changing a second copy.
    monkeypatch.setitem(
        domain.CUSTOMER_CANCELLABLE, OrderPaymentMethod.COD, {OrderStatus.PENDING}
    )
    order = make_order(db_session, method="cod", user_id=mock_user_auth.id)
    response = client.post(f"/api/v1/orders/{order.id}/cancel")
    assert response.status_code == 200, response.json()
