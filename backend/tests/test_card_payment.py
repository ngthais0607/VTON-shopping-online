"""Money that arrived at Stripe is written down once, whoever brings the news."""

import json

import pytest

from app.features.orders.model import Payment
from app.features.users.model import User
from app.integrations.queue import get_task_queue
from app.main import app
from tests.order_helpers import make_card_order, make_order, stock

WEBHOOK = "/api/v1/orders/stripe-webhook"


@pytest.fixture
def emails(client):
    """The orders whose receipt email was queued."""
    sent = []

    class Queue:
        async def enqueue(self, task_name, order_id, **options):
            assert task_name == "send_payment_received_email_task"
            sent.append(order_id)

    app.dependency_overrides[get_task_queue] = Queue
    return sent


@pytest.fixture
def order(db_session, fake_stripe, mock_user_auth):
    order = make_card_order(db_session, fake_stripe, user_id=mock_user_auth.id)
    fake_stripe.calls.clear()
    return order


def _tell(client, fake_stripe, session_id, signature=None):
    return client.post(
        WEBHOOK,
        content=json.dumps({"session": session_id}),
        headers={"Stripe-Signature": signature or fake_stripe.signature},
    )


def _look(client, order):
    """The shopper opens the order page."""
    return client.post(f"/api/v1/orders/track/{order.public_code}/payment")


def _payments(db_session):
    db_session.expire_all()
    return [(p.status, p.amount) for p in db_session.query(Payment)]


# --------------------------------------------------------------------- Stripe calls the shop


def test_payment_reported_many_times_is_recorded_once(
    client, db_session, fake_stripe, order, emails
):
    session = fake_stripe.pay(order)

    answers = [_tell(client, fake_stripe, session.id) for _ in range(3)]

    assert [a.status_code for a in answers] == [200, 200, 200]
    assert [a.json()["status"] for a in answers] == [
        "success",
        "already_processed",
        "already_processed",
    ]
    assert _payments(db_session) == [("paid", 500_000)]
    assert order.status == "paid"
    assert order.paid_at == order.payments[0].paid_at is not None
    assert stock(order) == (0, 1)
    assert emails == [order.id]


@pytest.mark.parametrize("signature", ["wrong", " "])
def test_call_not_signed_by_stripe_changes_nothing(
    client, db_session, fake_stripe, order, emails, signature
):
    session = fake_stripe.pay(order)

    refused = _tell(client, fake_stripe, session.id, signature=signature)

    assert refused.status_code == 400
    assert refused.json()["code"] == "invalid_webhook"
    assert _payments(db_session) == [("pending", 500_000)]
    assert fake_stripe.calls == []
    assert emails == []


def test_missing_signature_is_refused(client, order):
    assert client.post(WEBHOOK, content=b"{}").status_code == 400


def test_the_shop_asks_stripe_instead_of_believing_the_call(
    client, db_session, fake_stripe, order, emails
):
    # The call says "finished", but Stripe still shows an open, unpaid page.
    answer = _tell(client, fake_stripe, fake_stripe.session_of(order).id)

    assert answer.json() == {"status": "ignored"}
    assert fake_stripe.calls == ["get_session"]
    assert order.status == "pending"
    assert emails == []


@pytest.mark.parametrize("session_id", [None, "cs_test_unknown"])
def test_other_events_and_unknown_pages_are_ignored(client, fake_stripe, session_id):
    answer = _tell(client, fake_stripe, session_id)
    assert (answer.status_code, answer.json()) == (200, {"status": "ignored"})


def test_payment_for_another_shop_is_ignored(client, db_session, fake_stripe, order):
    session = fake_stripe.pay(order)
    db_session.delete(order)  # the same Stripe account, a database without this order
    db_session.commit()

    assert _tell(client, fake_stripe, session.id).json() == {"status": "ignored"}


def test_stripe_sends_the_news_again_when_the_shop_could_not_check(
    client, db_session, fake_stripe, order
):
    session = fake_stripe.pay(order)
    fake_stripe.down = True

    failed = _tell(client, fake_stripe, session.id)

    assert failed.status_code == 503  # Stripe repeats every call that fails
    assert _payments(db_session) == [("pending", 500_000)]
    fake_stripe.down = False
    assert _tell(client, fake_stripe, session.id).json()["status"] == "success"


def test_payment_after_the_deadline_still_counts_while_the_stock_is_held(
    client, db_session, fake_stripe, mock_user_auth, emails
):
    order = make_card_order(db_session, fake_stripe, minutes_left=-1)
    session = fake_stripe.pay(order)

    assert _tell(client, fake_stripe, session.id).json()["status"] == "success"
    assert (order.status, stock(order)) == ("paid", (0, 1))


@pytest.mark.parametrize("closed_as", ["cancelled", "expired"])
def test_money_for_a_closed_order_is_left_for_an_admin(
    client, db_session, fake_stripe, order, emails, mock_admin_auth, closed_as
):
    session = fake_stripe.pay(order)
    order.status = order.payments[0].status = closed_as
    order.items[0].variant.reserved_quantity = 0
    db_session.commit()

    assert _tell(client, fake_stripe, session.id).json()["status"] == "late_payment"
    assert _tell(client, fake_stripe, session.id).json()["status"] == (
        "already_processed"
    )

    db_session.refresh(order)
    assert order.status == closed_as
    assert order.paid_at is None
    assert stock(order) == (0, 0)
    assert emails == []
    (row,) = client.get("/api/v1/orders/late-payments").json()["items"]
    assert (row["order_id"], row["status"]) == (order.id, "late_payment")
    assert (row["provider"], row["amount"]) == ("stripe", 500_000)
    assert row["customer_name"] == "Buyer"
    assert row["paid_at"]


def test_wrong_amount_does_not_settle_the_order(
    client, db_session, fake_stripe, order, emails, mock_admin_auth
):
    session = fake_stripe.pay(order, amount=400_000)

    assert _tell(client, fake_stripe, session.id).json()["status"] == (
        "amount_mismatch"
    )

    assert _payments(db_session) == [("amount_mismatch", 400_000)]
    assert (order.status, stock(order)) == ("pending", (1, 0))
    assert emails == []
    (row,) = client.get("/api/v1/orders/late-payments").json()["items"]
    assert row["status"] == "amount_mismatch"
    # The page is used up: the shopper must not be sent there again.
    assert _look(client, order).json()["checkout_url"] is None


@pytest.mark.parametrize("total", ["15000.49", "15000.50"])
def test_price_with_a_fraction_is_compared_as_it_was_charged(
    client, db_session, fake_stripe, total, emails
):
    order = make_card_order(db_session, fake_stripe, total=total)
    session = fake_stripe.pay(order)
    assert _tell(client, fake_stripe, session.id).json()["status"] == "success"


def test_payment_without_a_saved_page_is_still_recorded(
    client, db_session, fake_stripe, order, emails
):
    session = fake_stripe.pay(order)
    db_session.query(Payment).delete()
    db_session.commit()

    assert _tell(client, fake_stripe, session.id).json()["status"] == "success"
    assert _payments(db_session) == [("paid", 500_000)]


# --------------------------------------------------------------------- the shopper comes back


def test_shopper_who_comes_back_sees_the_payment_without_any_webhook(
    client, db_session, fake_stripe, order, emails
):
    session = fake_stripe.pay(order)

    first, again = _look(client, order), _look(client, order)

    settled = {"status": "paid", "payment_status": "paid", "checkout_url": None}
    assert (first.status_code, first.json()) == (200, settled)
    assert again.json() == settled
    assert _tell(client, fake_stripe, session.id).json()["status"] == (
        "already_processed"
    )
    assert stock(order) == (0, 1)
    assert emails == [order.id]


def test_shopper_who_left_the_page_can_go_back_to_it(client, fake_stripe, order):
    for _ in range(2):
        assert _look(client, order).json() == {
            "status": "pending",
            "payment_status": "pending",
            "checkout_url": fake_stripe.session_of(order).url,
        }
    assert len(fake_stripe.sessions) == 1


def test_page_is_opened_later_when_stripe_was_down_at_checkout(
    client, db_session, fake_stripe, mock_user_auth
):
    order = make_order(db_session, user_id=mock_user_auth.id)

    answer = _look(client, order).json()

    assert answer["checkout_url"] == fake_stripe.session_of(order).url
    assert _payments(db_session) == [("pending", 500_000)]


@pytest.mark.parametrize("has_page", [True, False])
def test_nobody_is_sent_to_pay_after_the_deadline(
    client, db_session, fake_stripe, mock_user_auth, has_page
):
    make = make_card_order if has_page else lambda db, _, **f: make_order(db, **f)
    order = make(db_session, fake_stripe, user_id=mock_user_auth.id, minutes_left=-1)
    sessions = len(fake_stripe.sessions)

    answer = _look(client, order)

    assert (answer.status_code, answer.json()["checkout_url"]) == (200, None)
    assert len(fake_stripe.sessions) == sessions


@pytest.mark.parametrize(
    ("method", "status"),
    [
        ("cod", "confirmed"),
        ("vietqr", "pending"),
        ("stripe", "cancelled"),
        ("stripe", "expired"),
        ("stripe", "delivered"),
    ],
)
def test_stripe_is_not_asked_about_an_order_that_awaits_no_card(
    client, db_session, fake_stripe, mock_user_auth, method, status
):
    order = make_order(
        db_session, method=method, status=status, user_id=mock_user_auth.id
    )
    answer = _look(client, order).json()
    assert (answer["status"], answer["checkout_url"]) == (status, None)
    assert fake_stripe.calls == []


@pytest.mark.parametrize("has_page", [True, False])
def test_shopper_is_told_when_stripe_cannot_be_asked(
    client, db_session, fake_stripe, mock_user_auth, has_page
):
    order = make_order(db_session, user_id=mock_user_auth.id)
    if has_page:
        _look(client, order)
    fake_stripe.down = True

    answer = _look(client, order)

    assert answer.status_code == 503
    assert answer.json()["code"] == "card_payment_unavailable"
    assert (order.status, stock(order)) == ("pending", (1, 0))


def test_nothing_is_locked_while_stripe_is_asked(
    client, db_session, fake_stripe, order
):
    seen = []
    fake_stripe.meanwhile["get_session"] = lambda: seen.append(
        db_session.in_transaction()
    )
    _look(client, order)
    assert seen == [False]


def test_only_the_buyer_or_an_admin_may_ask(
    client, db_session, fake_stripe, mock_user_auth
):
    from app.core.security import get_current_user

    stranger = User(username="other", email="other@test.com", password_hash="x")
    admin = User(
        username="boss", email="boss@test.com", password_hash="x", role="admin"
    )
    db_session.add_all([stranger, admin])
    db_session.commit()
    order = make_card_order(db_session, fake_stripe, user_id=mock_user_auth.id)

    app.dependency_overrides[get_current_user] = lambda: stranger
    assert _look(client, order).status_code == 403
    app.dependency_overrides[get_current_user] = lambda: admin
    assert _look(client, order).status_code == 200
    del app.dependency_overrides[get_current_user]
    assert _look(client, order).status_code == 401


def test_unknown_order_has_no_payment(client, mock_user_auth):
    answer = client.post("/api/v1/orders/track/nope/payment")
    assert (answer.status_code, answer.json()["code"]) == (404, "order_not_found")


def test_address_of_the_page_is_not_in_the_public_tracking(client, order):
    # Anyone with the tracking link can read that page.
    tracking = client.get(f"/api/v1/orders/track/{order.public_code}")
    assert tracking.json()["payment_status"] == "pending"
    assert "checkout.stripe.com" not in tracking.text
