"""Placing a card order: one order, one stock reservation and one page on Stripe."""

from datetime import timedelta, timezone

import pytest

from app.features.orders.model import Order, Payment
from app.features.products.variant_model import ProductVariant
from app.features.users.model import User
from app.integrations.queue import get_task_queue
from app.integrations.stripe_checkout import PaymentUnavailable
from app.main import app
from tests.factories import make_product, make_variant
from tests.order_helpers import make_order
from tests.rule_helpers import SHIPPING

URL = "/api/v1/orders/checkout-cart"
KEY = {"Idempotency-Key": "cart-1"}


class _Queue:
    async def enqueue(self, *args, **options):
        return None


@pytest.fixture(autouse=True)
def _queue(client):
    app.dependency_overrides[get_task_queue] = _Queue


@pytest.fixture
def cart(db_session, mock_user_auth):
    product = make_product(db_session, name="Linen shirt", price=250_000)
    db_session.commit()
    return {
        **SHIPPING,
        "items": [{"variant_id": product.variants[0].id, "quantity": 2}],
    }


def _reserved(db_session) -> int:
    db_session.expire_all()
    return sum(v.reserved_quantity for v in db_session.query(ProductVariant))


def test_card_order_holds_its_stock_and_sends_the_shopper_to_stripe(
    client, db_session, cart, fake_stripe
):
    response = client.post(URL, json=cart)  # a card is the default

    assert response.status_code == 201, response.text
    body = response.json()
    order = db_session.query(Order).one()
    session = fake_stripe.session_of(order)
    assert body["payment_method"] == "stripe"
    assert body["checkout_url"] == session.url
    assert body["orders"][0]["status"] == "pending"
    assert body["orders"][0]["payment_status"] == "pending"
    assert _reserved(db_session) == 2
    payment = db_session.query(Payment).one()
    assert (payment.order_id, payment.provider, payment.status) == (
        order.id,
        "stripe",
        "pending",
    )
    assert payment.provider_transaction_id == session.id
    assert payment.checkout_url == session.url
    assert (payment.amount, payment.currency) == (500_000, "VND")


def test_stripe_is_told_what_is_bought_but_not_by_whom(
    client, db_session, cart, fake_stripe
):
    cap = make_product(db_session, name="Cap", auto_create_variant=False)
    navy = make_variant(
        db_session, product_id=cap.id, size="L", color_name="Navy", price=100_000
    )
    db_session.commit()
    cart["items"].append({"variant_id": navy.id, "quantity": 1})
    client.post(URL, json={**cart, "notes": "Ring twice"})

    order = db_session.query(Order).one()
    request = fake_stripe.requests[order.public_code]
    assert request.title == f"TrueLook order #{order.id}"
    assert request.description == (
        "2 x Linen shirt (Default, ONE_SIZE), 1 x Cap (Navy, L)"
    )
    assert request.amount == 600_000
    assert request.return_url == (
        f"http://localhost:3000/store/orders/{order.public_code}"
    )
    # Stripe asks for at least 30 minutes, also when the page opens at the last moment.
    assert request.expires_at == order.expires_at.replace(
        tzinfo=timezone.utc
    ) + timedelta(minutes=31)
    for private in (*SHIPPING.values(), "Ring twice", "customer@test.com"):
        assert private not in repr(request)


def test_long_cart_still_fits_in_the_description(client, db_session, cart, fake_stripe):
    cart["items"] = []
    for number in range(20):
        product = make_product(db_session, name=f"{number} " + "Long name " * 20)
        cart["items"].append({"variant_id": product.variants[0].id, "quantity": 10})
        product.variants[0].price = 15_000
    db_session.commit()

    assert client.post(URL, json=cart).status_code == 201
    (request,) = fake_stripe.requests.values()
    assert len(request.description) == 500


def test_the_same_request_again_gives_the_same_page(
    client, db_session, cart, fake_stripe
):
    first = client.post(URL, headers=KEY, json=cart)
    again = client.post(URL, headers=KEY, json=cart)

    assert again.status_code == 201
    assert again.json() == first.json()
    assert first.json()["checkout_url"]
    assert db_session.query(Order).count() == 1
    assert db_session.query(Payment).count() == 1
    assert _reserved(db_session) == 2
    assert fake_stripe.calls == ["create_session"]


def test_order_survives_when_stripe_does_not_answer(
    client, db_session, cart, fake_stripe
):
    fake_stripe.down = True
    first = client.post(URL, headers=KEY, json=cart)

    assert first.status_code == 201
    assert first.json()["checkout_url"] is None
    assert first.json()["orders"][0]["status"] == "pending"
    assert _reserved(db_session) == 2

    fake_stripe.down = False
    again = client.post(URL, headers=KEY, json=cart)
    order = db_session.query(Order).one()
    assert again.json()["checkout_url"] == fake_stripe.session_of(order).url


def test_a_page_whose_address_was_lost_is_found_again(
    client, db_session, cart, fake_stripe
):
    def lose_the_answer():
        raise PaymentUnavailable()

    fake_stripe.meanwhile["create_session"] = lose_the_answer
    assert client.post(URL, headers=KEY, json=cart).json()["checkout_url"] is None
    assert len(fake_stripe.sessions) == 1  # Stripe did open it

    again = client.post(URL, headers=KEY, json=cart).json()
    order = db_session.query(Order).one()
    assert again["checkout_url"] == fake_stripe.session_of(order).url
    assert len(fake_stripe.sessions) == 1


@pytest.mark.parametrize("state", ["cancelled", "expired", "paid", "overdue"])
def test_repeated_request_does_not_send_a_closed_order_to_stripe(
    client, db_session, cart, state
):
    first = client.post(URL, headers=KEY, json=cart).json()
    order = db_session.get(Order, first["orders"][0]["id"])
    if state == "overdue":
        order.expires_at -= timedelta(hours=1)
    else:
        order.status = state
    db_session.commit()

    again = client.post(URL, headers=KEY, json=cart)

    assert again.status_code == 201
    assert again.json()["orders"][0]["id"] == order.id
    assert again.json()["orders"][0]["status"] == order.status
    assert again.json()["checkout_url"] is None


def test_nothing_is_locked_while_stripe_answers(client, db_session, cart, fake_stripe):
    open_transactions = []
    fake_stripe.meanwhile["create_session"] = lambda: open_transactions.append(
        db_session.in_transaction()
    )
    assert client.post(URL, headers=KEY, json=cart).json()["checkout_url"]
    assert open_transactions == [False]


@pytest.mark.parametrize("closed_as", ["cancelled", "expired"])
def test_page_of_an_order_closed_meanwhile_is_not_handed_out(
    client, db_session, cart, fake_stripe, closed_as
):
    def close_the_order():
        db_session.query(Order).one().status = closed_as
        db_session.commit()

    fake_stripe.meanwhile["create_session"] = close_the_order
    response = client.post(URL, json=cart)

    assert response.status_code == 201
    assert response.json()["checkout_url"] is None
    assert response.json()["orders"][0]["status"] == closed_as
    (session,) = fake_stripe.sessions.values()
    assert session.status == "expired"  # nobody can pay for it
    assert db_session.query(Payment).count() == 0


def test_page_saved_by_a_parallel_request_is_used(
    client, db_session, cart, fake_stripe
):
    def parallel_request():
        order = db_session.query(Order).one()
        db_session.add(
            Payment(
                order_id=order.id,
                provider="stripe",
                provider_transaction_id=f"cs_test_{order.public_code}",
                amount=500_000,
                status="pending",
                checkout_url=fake_stripe.session_of(order).url,
            )
        )
        db_session.commit()

    fake_stripe.meanwhile["create_session"] = parallel_request
    response = client.post(URL, json=cart)

    assert response.status_code == 201
    (session,) = fake_stripe.sessions.values()
    assert response.json()["checkout_url"] == session.url
    assert db_session.query(Payment).count() == 1


def test_without_a_stripe_key_only_cash_on_delivery_works(
    client, db_session, cart, fake_stripe
):
    fake_stripe.enabled = False
    refused = client.post(URL, json=cart)

    assert refused.status_code == 503
    assert refused.json()["code"] == "card_payment_unavailable"
    assert "cash on delivery" in refused.json()["message"].lower()
    assert db_session.query(Order).count() == 0
    assert _reserved(db_session) == 0

    cod = client.post(URL, json={**cart, "payment_method": "cod"})
    assert cod.status_code == 201
    assert cod.json()["orders"][0]["status"] == "confirmed"
    assert cod.json()["checkout_url"] is None


@pytest.mark.parametrize(
    ("price", "accepted"),
    [
        (0, False),
        ("14999.49", False),
        ("14999.50", True),
        (15_000, True),
        (999_999_999, True),
        ("999999999.50", False),
    ],
)
def test_card_orders_stay_within_what_stripe_accepts(
    client, db_session, cart, fake_stripe, price, accepted
):
    product = make_product(db_session, name="Priced", price=price)
    db_session.commit()
    cart["items"] = [{"variant_id": product.variants[0].id, "quantity": 1}]

    response = client.post(URL, json=cart)

    if accepted:
        assert response.status_code == 201, response.text
        assert response.json()["checkout_url"]
        return
    assert response.status_code == 400
    assert response.json()["code"] == "card_amount_unsupported"
    assert db_session.query(Order).count() == 0
    assert fake_stripe.calls == []
    assert client.post(URL, json={**cart, "payment_method": "cod"}).status_code == 201


def test_fractional_price_is_charged_as_it_is_shown(
    client, db_session, cart, fake_stripe
):
    product = make_product(db_session, name="Fraction", price="15000.50")
    db_session.commit()
    cart["items"] = [{"variant_id": product.variants[0].id, "quantity": 1}]

    client.post(URL, json=cart)

    (request,) = fake_stripe.requests.values()
    assert request.amount == 15_001


def test_currency_code_in_small_letters_is_still_dong(client, db_session, cart):
    product = make_product(db_session, name="Typed", price=20_000, currency="vnd")
    db_session.commit()
    cart["items"] = [{"variant_id": product.variants[0].id, "quantity": 1}]

    answer = client.post(URL, json=cart).json()

    assert answer["orders"][0]["currency"] == "VND"
    assert answer["checkout_url"]


def test_card_payment_is_in_dong_only(client, db_session, cart, fake_stripe):
    product = make_product(db_session, name="Imported", price=100, currency="USD")
    db_session.commit()
    cart["items"] = [{"variant_id": product.variants[0].id, "quantity": 1}]

    response = client.post(URL, json=cart)

    assert response.status_code == 400
    assert response.json()["code"] == "unsupported_payment_currency"
    assert db_session.query(Order).count() == 0
    assert fake_stripe.calls == []


def test_bank_transfer_can_no_longer_be_chosen(client, db_session, cart):
    response = client.post(URL, json={**cart, "payment_method": "vietqr"})
    assert response.status_code == 422
    assert db_session.query(Order).count() == 0


def test_shopper_cannot_hold_stock_with_many_unpaid_orders(client, db_session, cart):
    cart["items"][0]["quantity"] = 1
    for _ in range(5):
        assert client.post(URL, json=cart).status_code == 201
    refused = client.post(URL, json=cart)
    assert refused.status_code == 429
    assert refused.json()["code"] == "too_many_pending_orders"
    assert _reserved(db_session) == 5


# --------------------------------------------------------------------- order again


@pytest.mark.parametrize("method", ["stripe", "vietqr"])
def test_order_again_opens_a_page_for_a_new_card_order(
    client, db_session, mock_user_auth, fake_stripe, method
):
    old = make_order(
        db_session, method=method, status="expired", user_id=mock_user_auth.id
    )

    response = client.post(f"/api/v1/orders/track/{old.public_code}/reorder")

    assert response.status_code == 201, response.text
    body = response.json()
    new = db_session.get(Order, body["orders"][0]["id"])
    assert new.id != old.id
    assert (new.status, new.payment_method) == ("pending", "stripe")
    assert body["checkout_url"] == fake_stripe.session_of(new).url


def test_ordering_again_twice_with_one_key_places_one_order(
    client, db_session, mock_user_auth
):
    old = make_order(db_session, status="expired", user_id=mock_user_auth.id)
    url = f"/api/v1/orders/track/{old.public_code}/reorder"

    first = client.post(url, headers=KEY)
    again = client.post(url, headers=KEY)

    assert first.status_code == again.status_code == 201
    assert again.json() == first.json()
    assert db_session.query(Order).count() == 2


def test_order_again_belongs_to_the_customer_when_an_admin_does_it(
    client, db_session, mock_user_auth
):
    from app.core.security import get_current_user

    old = make_order(db_session, status="cancelled", user_id=mock_user_auth.id)
    admin = User(
        username="helper", email="helper@test.com", password_hash="x", role="admin"
    )
    db_session.add(admin)
    db_session.commit()
    app.dependency_overrides[get_current_user] = lambda: admin

    response = client.post(f"/api/v1/orders/track/{old.public_code}/reorder")

    assert response.status_code == 201
    assert response.json()["orders"][0]["user_id"] == mock_user_auth.id
