"""Orders in a known state and a Stripe kept in memory, shared by the order tests."""

import json
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from threading import Lock
from typing import TypeVar

from sqlalchemy.orm import Session

from app.features.orders.model import Order, OrderItem
from app.features.orders.payments import open_payment_page
from app.integrations.stripe_checkout import (
    CheckoutSession,
    InvalidWebhook,
    PaymentUnavailable,
    RefundRefused,
    SessionRequest,
)
from tests.factories import make_product

Answer = TypeVar("Answer")


class PageClosed(AssertionError):
    """Stripe takes money only on an open page."""


class FakeStripe:
    """A payment gateway that keeps, refuses and repeats things the way Stripe does."""

    signature = "signed by Stripe"

    def __init__(self) -> None:
        self.enabled = True
        self.down = False
        self.refuses_refunds = False
        self.payment_in_progress = False  # Stripe closes no page at that moment
        self.requests: dict[str, SessionRequest] = {}  # by order code
        self.sessions: dict[str, CheckoutSession] = {}  # by session id
        self.refunds: list[str] = []  # an order code for every refund Stripe made
        self.calls: list[str] = []
        # What happens once between Stripe doing the work and its answer arriving.
        self.meanwhile: dict[str, Callable[[], None]] = {}
        self._one_at_a_time = Lock()

    def create_session(self, request: SessionRequest) -> CheckoutSession:
        def work() -> CheckoutSession:
            session = CheckoutSession(
                id=f"cs_test_{request.order_code}",
                status="open",
                paid=False,
                url=f"https://checkout.stripe.com/c/pay/cs_test_{request.order_code}",
                amount=request.amount,
                currency="vnd",
                order_code=request.order_code,
            )
            if self.requests.setdefault(request.order_code, request) != request:
                raise PaymentUnavailable()  # the same key for something else
            self.sessions.setdefault(session.id, session)
            return (
                session  # a repeated key repeats the first answer, whatever came after
            )

        return self._answer("create_session", work)

    def get_session(self, session_id: str) -> CheckoutSession | None:
        return self._answer("get_session", lambda: self.sessions.get(session_id))

    def close_session(self, session_id: str) -> CheckoutSession | None:
        def work() -> CheckoutSession | None:
            session = self.sessions.get(session_id)
            if session is None or session.status == "expired":
                return None
            if session.status == "open" and not self.payment_in_progress:
                self.sessions[session_id] = replace(session, status="expired", url=None)
                return None
            return session

        return self._answer("close_session", work)

    def refund(self, session_id: str, order_code: str) -> None:
        def work() -> None:
            if self.refuses_refunds or not self.sessions[session_id].paid:
                raise RefundRefused("Stripe did not refund this payment.")
            if order_code not in self.refunds:
                self.refunds.append(order_code)

        self._answer("refund", work)

    def completed_session_id(self, payload: bytes, signature: str | None) -> str | None:
        # test_stripe_gateway.py covers real signatures.
        if signature != self.signature:
            raise InvalidWebhook("This call is not signed by Stripe")
        return json.loads(payload)["session"]

    def session_of(self, order: Order) -> CheckoutSession:
        return self.sessions[f"cs_test_{order.public_code}"]

    def pay(self, order: Order, amount: int | None = None) -> CheckoutSession:
        """The shopper pays on Stripe's page."""
        with self._one_at_a_time:
            session = self.session_of(order)
            if session.status != "open":
                raise PageClosed(session.status)
            paid = replace(session, status="complete", paid=True, url=None)
            if amount is not None:
                paid = replace(paid, amount=amount)
            self.sessions[session.id] = paid
            return paid

    def _answer(self, call: str, work: Callable[[], Answer]) -> Answer:
        self.calls.append(call)
        if self.down or not self.enabled:
            raise PaymentUnavailable()
        with self._one_at_a_time:
            answer = work()
        if interruption := self.meanwhile.pop(call, None):
            interruption()
        return answer


def make_order(
    db: Session,
    *,
    method: str = "stripe",
    status: str = "pending",
    total: Decimal | int = 500_000,
    user_id: int | None = None,
    minutes_left: int = 30,
) -> Order:
    """One unit of a new product, with the stock counters an order in this state holds."""
    sold = status == "paid" or (method != "cod" and status in ("shipped", "delivered"))
    released = status in ("cancelled", "expired")
    now = datetime.now(timezone.utc)
    product = make_product(
        db,
        price=total,
        stock_quantity=10,
        reserved_quantity=int(not sold and not released),
        sold_quantity=int(sold),
    )
    variant = product.variants[0]
    order = Order(
        user_id=user_id,
        total_amount=total,
        currency="VND",
        status=status,
        payment_method=method,
        customer_name="Buyer",
        customer_phone="0901234567",
        shipping_address="1 Test Street, Hanoi",
        expires_at=None if method == "cod" else now + timedelta(minutes=minutes_left),
        paid_at=now if sold else None,
    )
    order.items = [
        OrderItem(
            product_id=product.id,
            product_name=product.name,
            variant_id=variant.id,
            sku=variant.sku,
            size=variant.size,
            color_name=variant.color_name,
            unit_price=total,
            quantity=1,
            subtotal=total,
        )
    ]
    db.add(order)
    db.commit()
    return order


def make_card_order(db: Session, stripe: FakeStripe, **fields) -> Order:
    """An unpaid card order whose payment page is open."""
    order = make_order(db, **fields)
    assert open_payment_page(db, stripe, order)
    return order


def stock(order: Order) -> tuple[int, int]:
    """(reserved, sold) of the one variant in an order from make_order."""
    variant = order.items[0].variant
    return variant.reserved_quantity, variant.sold_quantity
