from datetime import datetime, timedelta, timezone

import pytest

from app.core.security import get_current_user
from app.features.orders.model import Order
from app.features.users.model import User
from app.integrations.queue import get_task_queue
from app.main import app
from tests.factories import make_product
from tests.rule_helpers import SHIPPING

URL = "/api/v1/orders/checkout-cart"
KEY = {"Idempotency-Key": "cart-1"}


@pytest.fixture
def cart(client, db_session, mock_user_auth):
    product = make_product(
        db_session, name="One checkout", price=100, currency="VND", stock_quantity=2
    )
    db_session.add(product)
    db_session.commit()
    variant = product.variants[0]
    return {**SHIPPING, "items": [{"variant_id": variant.id, "quantity": 1}]}, variant


@pytest.mark.parametrize("method", ["cod", "vietqr"])
def test_replayed_checkout_has_one_order_reservation_and_notification(
    client, db_session, cart, method
):
    body, variant = cart
    body["payment_method"] = method
    body["items"][0]["quantity"] = 2
    notifications = []

    class Queue:
        async def enqueue(self, name, order_id):
            notifications.append((name, order_id))

    app.dependency_overrides[get_task_queue] = Queue
    first = client.post(URL, headers=KEY, json=body)
    assert first.status_code == 201
    replay = client.post(URL, headers=KEY, json=body)
    assert replay.status_code == 201
    assert replay.json() == first.json()
    assert db_session.query(Order).count() == 1
    assert variant.reserved_quantity == 2
    assert notifications == [
        ("send_order_confirmation_email_task", first.json()["orders"][0]["id"])
    ]


@pytest.mark.parametrize("state", ["cancelled", "paid", "overdue"])
def test_retry_returns_current_order_without_obsolete_qr(
    client, db_session, cart, state
):
    body, _ = cart
    body["payment_method"] = "vietqr"
    first = client.post(URL, headers=KEY, json=body).json()
    assert first["vietqr"]
    order = db_session.get(Order, first["orders"][0]["id"])
    if state == "overdue":
        order.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    else:
        order.status = state
    db_session.commit()
    replay = client.post(URL, headers=KEY, json=body)
    assert replay.status_code == 201
    assert replay.json()["orders"][0]["id"] == order.id
    assert replay.json()["orders"][0]["status"] == order.status
    assert not replay.json().get("vietqr")


def test_key_conflicts_on_payload_changes_but_is_scoped_to_buyer(
    client, db_session, cart
):
    body, variant = cart
    first = client.post(URL, headers=KEY, json=body)
    assert first.status_code == 201
    changed = client.post(URL, headers=KEY, json={**body, "notes": "different"})
    assert changed.status_code == 409
    assert changed.json()["code"] == "idempotency_key_conflict"
    assert variant.reserved_quantity == 1
    other = User(username="second", email="second@example.test", password_hash="x")
    db_session.add(other)
    db_session.commit()
    app.dependency_overrides[get_current_user] = lambda: other
    second = client.post(URL, headers=KEY, json=body)
    assert second.status_code == 201
    assert second.json()["orders"][0]["user_id"] == other.id
    assert variant.reserved_quantity == 2


def test_failed_checkout_does_not_claim_key(client, db_session, cart):
    body, variant = cart
    body["items"][0]["quantity"] = 3
    assert client.post(URL, headers=KEY, json=body).status_code == 409
    body["items"][0]["quantity"] = 1
    assert client.post(URL, headers=KEY, json=body).status_code == 201
    assert db_session.query(Order).count() == 1
    assert variant.reserved_quantity == 1


@pytest.mark.parametrize("key", ["", "x" * 65])
def test_invalid_key_never_creates_an_order(client, db_session, cart, key):
    body, _ = cart
    response = client.post(URL, headers={"Idempotency-Key": key}, json=body)
    assert response.status_code == 422
    assert db_session.query(Order).count() == 0
