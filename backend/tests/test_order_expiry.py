"""The job that releases the stock of orders nobody paid for in time."""

import pytest

from app.features.orders.service import expire_pending_orders
from tests.order_helpers import make_card_order, make_order, stock


@pytest.fixture
def run(db_session, fake_stripe):
    """One run of the job: how many orders expired, and which ones turned out paid."""

    def run_once():
        paid = []
        fake_stripe.calls.clear()
        expired = expire_pending_orders(db_session, fake_stripe, paid.append)
        db_session.expire_all()
        return expired, paid

    return run_once


def _money(order):
    return [payment.status for payment in order.payments]


def test_overdue_order_loses_its_page_and_its_stock(db_session, fake_stripe, run):
    order = make_card_order(db_session, fake_stripe, minutes_left=-1)

    assert run() == (1, [])

    assert fake_stripe.session_of(order).status == "expired"
    assert (order.status, _money(order), stock(order)) == (
        "expired",
        ["expired"],
        (0, 0),
    )
    assert run() == (0, [])


def test_order_paid_at_the_last_moment_is_kept(db_session, fake_stripe, run):
    order = make_card_order(db_session, fake_stripe, minutes_left=-1)
    fake_stripe.pay(order)

    assert run() == (0, [order.id])

    assert (order.status, _money(order), stock(order)) == ("paid", ["paid"], (0, 1))
    assert run() == (0, [])  # no second receipt


def test_payment_is_found_after_the_worker_was_off_for_a_day(
    db_session, fake_stripe, run
):
    order = make_card_order(db_session, fake_stripe, minutes_left=-24 * 60)
    fake_stripe.pay(order)

    assert run() == (0, [order.id])
    assert order.status == "paid"


def test_order_waits_while_a_payment_is_going_through(db_session, fake_stripe, run):
    order = make_card_order(db_session, fake_stripe, minutes_left=-1)
    fake_stripe.payment_in_progress = True

    assert run() == (0, [])
    assert (order.status, stock(order)) == ("pending", (1, 0))

    fake_stripe.payment_in_progress = False
    assert run() == (1, [])


def test_stripe_being_down_holds_back_only_the_orders_that_need_it(
    db_session, fake_stripe, run
):
    waiting = [
        make_card_order(db_session, fake_stripe, minutes_left=-1) for _ in range(3)
    ]
    no_page = make_order(db_session, minutes_left=-1)
    old_transfer = make_order(db_session, method="vietqr", minutes_left=-1)
    given_up = make_card_order(db_session, fake_stripe, minutes_left=-121)
    fake_stripe.down = True

    assert run() == (3, [])

    assert [order.status for order in waiting] == ["pending"] * 3
    assert [stock(order) for order in waiting] == [(1, 0)] * 3
    # A page lives half an hour longer than its order: this one has closed by itself.
    assert [o.status for o in (no_page, old_transfer, given_up)] == ["expired"] * 3
    # Every try can take half a minute, so one is enough to know.
    assert fake_stripe.calls == ["close_session"]

    fake_stripe.down = False
    assert run() == (3, [])


def test_nothing_is_locked_while_stripe_is_asked(db_session, fake_stripe, run):
    make_card_order(db_session, fake_stripe, minutes_left=-1)
    seen = []
    fake_stripe.meanwhile["close_session"] = lambda: seen.append(
        db_session.in_transaction()
    )
    run()
    assert seen == [False]


def test_order_cancelled_while_stripe_was_asked_is_left_alone(
    db_session, fake_stripe, run
):
    order = make_card_order(db_session, fake_stripe, minutes_left=-1)

    def shopper_cancels():
        order.status = order.payments[0].status = "cancelled"
        order.items[0].variant.reserved_quantity = 0
        db_session.commit()

    fake_stripe.meanwhile["close_session"] = shopper_cancels
    assert run() == (0, [])
    assert (order.status, _money(order), stock(order)) == (
        "cancelled",
        ["cancelled"],
        (0, 0),
    )


@pytest.mark.parametrize("method", ["stripe", "vietqr"])
@pytest.mark.parametrize("broken_first", [True, False])
def test_one_broken_order_does_not_stop_the_others(
    db_session, fake_stripe, run, caplog, broken_first, method
):
    def overdue():
        if method == "stripe":
            return make_card_order(db_session, fake_stripe, minutes_left=-1)
        return make_order(db_session, method=method, minutes_left=-1)

    first, second = overdue(), overdue()
    broken, healthy = (first, second) if broken_first else (second, first)
    # It should hold stock but does not, so expiring it is refused.
    broken.items[0].variant.reserved_quantity = 0
    db_session.commit()

    assert run() == (1, [])

    assert (healthy.status, stock(healthy)) == ("expired", (0, 0))
    assert broken.status == "pending"
    errors = [r.getMessage() for r in caplog.records if r.levelname == "ERROR"]
    assert errors == [f"Could not expire order id={broken.id}"]


def test_payment_that_cannot_be_recorded_does_not_stop_the_others(
    db_session, fake_stripe, run, caplog
):
    broken, healthy = (
        make_card_order(db_session, fake_stripe, minutes_left=-1) for _ in range(2)
    )
    for order in (broken, healthy):
        fake_stripe.pay(order)
    broken.items[0].variant.reserved_quantity = 0
    db_session.commit()

    assert run() == (0, [healthy.id])

    assert broken.status == "pending"
    errors = [r.getMessage() for r in caplog.records if r.levelname == "ERROR"]
    session_id = fake_stripe.session_of(broken).id
    assert errors == [f"Could not settle payment page {session_id}"]


def test_a_backlog_is_cleared_in_one_run(db_session, fake_stripe, run):
    # For example after the worker was down: nothing may wait behind a fixed batch.
    orders = [make_order(db_session, minutes_left=-1) for _ in range(60)]

    assert run() == (60, [])
    assert {stock(order) for order in orders} == {(0, 0)}


@pytest.mark.parametrize(
    "fields",
    [
        {"minutes_left": 5},
        {"method": "vietqr", "minutes_left": 5},
        {"method": "cod", "status": "confirmed"},
        {"status": "paid", "minutes_left": -1},
        {"status": "cancelled", "minutes_left": -1},
    ],
)
def test_other_orders_are_left_alone(db_session, run, fields):
    order = make_order(db_session, **fields)
    before = order.status, stock(order)
    assert run() == (0, [])
    assert (order.status, stock(order)) == before
