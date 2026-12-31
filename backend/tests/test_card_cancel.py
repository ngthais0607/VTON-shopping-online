"""Cancelling a card order: nobody can pay for it any more, or the money goes back."""

import pytest

from app.features.orders import transitions
from app.features.orders.model import Payment
from app.integrations.queue import get_task_queue
from app.integrations.stripe_checkout import PaymentUnavailable
from app.main import app
from tests.order_helpers import make_card_order, make_order, stock


@pytest.fixture(autouse=True)
def emails(client):
    sent = []

    class Queue:
        async def enqueue(self, task_name, order_id, **options):
            sent.append(task_name)

    app.dependency_overrides[get_task_queue] = Queue
    return sent


@pytest.fixture
def order(db_session, fake_stripe, mock_user_auth, mock_admin_auth):
    order = make_card_order(db_session, fake_stripe, user_id=mock_user_auth.id)
    fake_stripe.calls.clear()
    return order


@pytest.fixture
def paid_order(client, fake_stripe, order):
    fake_stripe.pay(order)
    assert _look(client, order).json()["status"] == "paid"
    fake_stripe.calls.clear()
    return order


def _look(client, order):
    return client.post(f"/api/v1/orders/track/{order.public_code}/payment")


def _customer_cancels(client, order):
    return client.post(f"/api/v1/orders/{order.id}/cancel")


def _admin_sets(client, order, status):
    return client.put(f"/api/v1/orders/{order.id}/status", json={"status": status})


def _money(order):
    return [payment.status for payment in order.payments]


# --------------------------------------------------------------------- not paid yet


def test_page_is_closed_before_the_stock_goes_back(
    client, db_session, fake_stripe, order
):
    seen = []

    def while_stripe_closes_the_page():
        seen.append((db_session.in_transaction(), order.status, stock(order)))
        db_session.commit()

    fake_stripe.meanwhile["close_session"] = while_stripe_closes_the_page
    response = _customer_cancels(client, order)

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "cancelled"
    assert response.json()["payment_status"] == "cancelled"
    assert seen == [(False, "pending", (1, 0))]
    assert fake_stripe.session_of(order).status == "expired"
    assert (_money(order), stock(order)) == (["cancelled"], (0, 0))
    assert fake_stripe.refunds == []


def test_shopper_who_has_just_paid_cannot_cancel(client, fake_stripe, order, emails):
    fake_stripe.pay(order)

    refused = _customer_cancels(client, order)

    assert refused.status_code == 409
    assert refused.json()["code"] == "order_already_paid"
    assert fake_stripe.refunds == []
    # The order page then records the payment and sends the receipt.
    assert _look(client, order).json()["status"] == "paid"
    assert stock(order) == (0, 1)
    assert emails == ["send_payment_received_email_task"]


def test_admin_cancelling_an_order_that_was_just_paid_returns_the_money(
    client, fake_stripe, order, emails
):
    fake_stripe.pay(order)

    response = _admin_sets(client, order, "cancelled")

    assert response.status_code == 200, response.text
    assert response.json()["payment_status"] == "refunded"
    assert fake_stripe.refunds == [order.public_code]
    assert (order.status, _money(order), stock(order)) == (
        "cancelled",
        ["refunded"],
        (0, 0),
    )
    assert emails == []


@pytest.mark.parametrize("by_admin", [True, False])
def test_order_stays_when_stripe_cannot_close_the_page(
    client, fake_stripe, order, by_admin
):
    def cancel():
        if by_admin:
            return _admin_sets(client, order, "cancelled")
        return _customer_cancels(client, order)

    fake_stripe.down = True
    failed = cancel()

    assert failed.status_code == 503
    assert failed.json()["code"] == "card_payment_unavailable"
    assert (order.status, _money(order), stock(order)) == (
        "pending",
        ["pending"],
        (1, 0),
    )
    fake_stripe.down = False
    assert cancel().status_code == 200


def test_order_stays_while_a_payment_is_going_through(client, fake_stripe, order):
    fake_stripe.payment_in_progress = True

    refused = _customer_cancels(client, order)

    assert refused.status_code == 409
    assert refused.json()["code"] == "card_payment_open"
    assert (order.status, stock(order)) == ("pending", (1, 0))


def test_order_without_a_page_is_cancelled_without_stripe(
    client, db_session, fake_stripe, mock_user_auth
):
    order = make_order(db_session, user_id=mock_user_auth.id)
    fake_stripe.down = True

    assert _customer_cancels(client, order).status_code == 200
    assert stock(order) == (0, 0)
    assert fake_stripe.calls == []


def test_page_opened_in_another_tab_at_the_last_moment_stops_the_cancel(
    client, db_session, fake_stripe, mock_user_auth, monkeypatch
):
    order = make_order(db_session, user_id=mock_user_auth.id)
    real_lock = transitions._resolve_and_lock_order_inventory

    def other_tab_wins(db, ids):
        monkeypatch.undo()
        db.add(
            Payment(
                order_id=order.id,
                provider="stripe",
                provider_transaction_id="cs_other_tab",
                amount=500_000,
                status="pending",
            )
        )
        db.commit()
        return real_lock(db, ids)

    monkeypatch.setattr(
        transitions, "_resolve_and_lock_order_inventory", other_tab_wins
    )
    refused = _customer_cancels(client, order)

    assert refused.status_code == 409
    assert refused.json()["code"] == "card_payment_open"
    db_session.refresh(order)
    assert (order.status, stock(order)) == ("pending", (1, 0))


# --------------------------------------------------------------------- already paid


@pytest.mark.parametrize("progress", [[], ["shipped"], ["shipped", "delivered"]])
def test_admin_cancel_returns_the_money_and_the_stock(
    client, fake_stripe, paid_order, progress
):
    for status in progress:
        assert _admin_sets(client, paid_order, status).status_code == 200
    assert fake_stripe.calls == []

    response = _admin_sets(client, paid_order, "cancelled")

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "cancelled"
    assert response.json()["payment_status"] == "refunded"
    assert fake_stripe.calls == ["refund"]
    assert fake_stripe.refunds == [paid_order.public_code]
    assert (_money(paid_order), stock(paid_order)) == (["refunded"], (0, 0))


def test_cancel_that_broke_off_after_the_refund_is_simply_repeated(
    client, fake_stripe, paid_order
):
    def lose_the_answer():
        raise PaymentUnavailable()

    fake_stripe.meanwhile["refund"] = lose_the_answer
    assert _admin_sets(client, paid_order, "cancelled").status_code == 503
    assert (paid_order.status, _money(paid_order)) == ("paid", ["paid"])

    assert _admin_sets(client, paid_order, "cancelled").status_code == 200
    assert fake_stripe.refunds == [paid_order.public_code]
    assert _money(paid_order) == ["refunded"]


def test_order_stays_paid_when_stripe_refuses_the_refund(
    client, fake_stripe, paid_order
):
    fake_stripe.refuses_refunds = True

    refused = _admin_sets(client, paid_order, "cancelled")

    assert (refused.status_code, refused.json()["code"]) == (409, "refund_refused")
    assert (paid_order.status, _money(paid_order), stock(paid_order)) == (
        "paid",
        ["paid"],
        (0, 1),
    )


def test_shopper_cannot_get_a_refund_by_cancelling(client, fake_stripe, paid_order):
    refused = _customer_cancels(client, paid_order)

    assert refused.status_code == 400
    assert refused.json()["code"] == "order_not_cancellable"
    assert fake_stripe.calls == []
    assert (paid_order.status, stock(paid_order)) == ("paid", (0, 1))


def test_second_cancel_does_not_reach_stripe(client, fake_stripe, paid_order):
    assert _admin_sets(client, paid_order, "cancelled").status_code == 200
    again = _admin_sets(client, paid_order, "cancelled")

    assert (again.status_code, again.json()["code"]) == (
        409,
        "invalid_order_transition",
    )
    assert fake_stripe.calls == ["refund"]
    assert stock(paid_order) == (0, 0)


def test_payment_reported_after_the_refund_changes_nothing(
    client, fake_stripe, paid_order, emails
):
    session = fake_stripe.session_of(paid_order)
    _admin_sets(client, paid_order, "cancelled")
    emails.clear()

    from tests.test_card_payment import _tell

    assert _tell(client, fake_stripe, session.id).json() == {
        "status": "already_processed"
    }
    assert (paid_order.status, _money(paid_order)) == ("cancelled", ["refunded"])
    assert emails == []


# --------------------------------------------------------------------- what an admin cannot claim


@pytest.mark.parametrize("status", ["paid", "expired"])
def test_only_stripe_says_whether_a_card_order_is_paid(
    client, fake_stripe, order, status
):
    refused = _admin_sets(client, order, status)

    assert refused.status_code == 400
    assert refused.json()["code"] == "card_status_managed_by_stripe"
    assert (order.status, _money(order), stock(order)) == (
        "pending",
        ["pending"],
        (1, 0),
    )
    assert fake_stripe.calls == []
