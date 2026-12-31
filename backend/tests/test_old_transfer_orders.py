"""Orders from when the shop took bank transfers. No new ones come, old ones can be finished."""

import pytest

from app.features.orders.model import Payment
from tests.order_helpers import make_order, stock

ORDERS = "/api/v1/orders"


@pytest.fixture(autouse=True)
def _signed_in(mock_admin_auth, mock_user_auth):
    pass


def _set(client, order, status):
    return client.put(f"{ORDERS}/{order.id}/status", json={"status": status})


def _payment_step(client, order):
    tracking = client.get(f"{ORDERS}/track/{order.public_code}").json()
    return tracking["timeline"][1]["description"]


def test_admin_confirms_the_transfer_and_delivers(client, db_session, fake_stripe):
    order = make_order(db_session, method="vietqr")

    for status in ("paid", "shipped", "delivered"):
        answer = _set(client, order, status)
        assert (answer.status_code, answer.json()["status"]) == (200, status)

    assert stock(order) == (0, 1)
    assert answer.json()["payment_method"] == "vietqr"
    assert _payment_step(client, order) == (
        "VietQR bank transfer verified by an administrator."
    )
    assert fake_stripe.calls == []


def test_transfer_that_the_bank_reported_is_still_told_apart(client, db_session):
    order = make_order(db_session, method="vietqr", status="paid")
    order.payments = [
        Payment(
            provider="vietqr",
            provider_transaction_id="FT1",
            amount=order.total_amount,
            status="paid",
        )
    ]
    db_session.commit()

    assert _payment_step(client, order) == (
        "VietQR transfer received and matched to this order."
    )


def test_transfer_is_not_confirmed_after_its_deadline(client, db_session):
    order = make_order(db_session, method="vietqr", minutes_left=-1)

    refused = _set(client, order, "paid")

    assert refused.status_code == 409
    assert (order.status, stock(order)) == ("pending", (1, 0))
    assert db_session.query(Payment).count() == 0
    assert _set(client, order, "expired").status_code == 200
    assert stock(order) == (0, 0)


def test_buyer_can_still_cancel_an_unpaid_order(
    client, db_session, fake_stripe, mock_user_auth
):
    order = make_order(db_session, method="vietqr", user_id=mock_user_auth.id)

    assert client.post(f"{ORDERS}/{order.id}/cancel").status_code == 200

    assert (order.status, stock(order)) == ("cancelled", (0, 0))
    assert fake_stripe.calls == []


def test_admin_can_cancel_a_paid_order_and_returns_the_money_by_hand(
    client, db_session, fake_stripe
):
    order = make_order(db_session, method="vietqr")
    _set(client, order, "paid")

    cancelled = _set(client, order, "cancelled")

    assert cancelled.status_code == 200
    # The shop cannot send money back to a bank account, so it does not claim it did.
    assert cancelled.json()["payment_status"] == "paid"
    assert stock(order) == (0, 0)
    assert fake_stripe.calls == []


@pytest.mark.parametrize(
    ("order_status", "rows", "shown"),
    [
        ("paid", ["paid", "duplicate_payment"], "paid"),
        ("cancelled", ["late_payment"], "late_payment"),
        ("pending", ["amount_mismatch"], "amount_mismatch"),
    ],
)
def test_money_that_settled_no_order_is_still_pointed_out(
    client, db_session, order_status, rows, shown
):
    order = make_order(db_session, method="vietqr", status=order_status)
    for number, status in enumerate(rows):
        db_session.add(
            Payment(
                order=order,
                provider="vietqr",
                provider_transaction_id=f"FT{number}",
                amount=order.total_amount,
                status=status,
            )
        )
    db_session.commit()

    recent = client.get("/api/v1/dashboard/recent-orders").json()[0]
    listed = client.get(f"{ORDERS}/late-payments").json()["items"]

    assert recent["payment_status"] == shown
    assert [row["status"] for row in listed] == [rows[-1]]
