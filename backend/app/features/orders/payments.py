"""Card payments: Stripe says what happened to the money, and this writes it down.

No database transaction stays open while Stripe answers: it may take many seconds, and
the locks and the connection would be missing elsewhere.
"""

import logging
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ConflictError, ForbiddenError
from app.core.money import to_vnd_amount
from app.core.schemas import Page
from app.features.dashboard.service import invalidate_dashboard_cache
from app.features.orders.constants import OrderPaymentMethod, OrderStatus
from app.features.orders.domain import OrderNotFoundError, awaiting_card_payment
from app.features.orders.model import Order, Payment
from app.features.orders.presenters import payment_status
from app.features.orders.schemas import (
    LatePaymentResponse,
    OrderPaymentResponse,
    StripeWebhookResponse,
)
from app.features.orders.transitions import lock_order, record_paid
from app.features.users.model import User
from app.integrations.stripe_checkout import (
    CheckoutSession,
    PaymentGateway,
    PaymentUnavailable,
    SessionRequest,
)

logger = logging.getLogger(__name__)

# Stripe refuses less than about half a euro, and some cards more than nine digits.
MIN_CARD_AMOUNT = 15_000
MAX_CARD_AMOUNT = 999_999_999

_PROVIDER = "stripe"
# Stripe keeps a page open for at least 30 minutes, also one opened at the last moment.
_PAGE_OUTLIVES_DEADLINE = timedelta(minutes=31)
# By then every page has closed by itself: stock is not held for longer if Stripe is down.
_WAIT_FOR_STRIPE = timedelta(hours=2)

# Told the order's id once, when its payment has been recorded.
OnPaid = Callable[[int], None]


def open_payment_page(db: Session, gateway: PaymentGateway, order: Order) -> str | None:
    """Where the shopper pays for this order, or None if nobody can pay for it any more.

    Safe to repeat: Stripe answers the same order with the same page. The caller has
    committed its own changes and checked that the order is still waiting for payment.
    """
    if order.payments:
        payment = _open_payment(order)
        return payment.checkout_url if payment else None
    order_id, request = order.id, _session_request(order)
    db.commit()
    session = gateway.create_session(request)

    order = (
        db.query(Order)
        .filter(Order.id == order_id)
        .populate_existing()
        .with_for_update()
        .one()
    )
    if order.status != OrderStatus.PENDING.value:
        db.commit()
        _close_quietly(gateway, session.id)
        return None
    db.add(
        Payment(
            order_id=order_id,
            provider=_PROVIDER,
            provider_transaction_id=session.id,
            amount=request.amount,
            currency="VND",
            status="pending",
            checkout_url=session.url,
        )
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()  # a parallel request has saved this page already
    return session.url


def record_payment(db: Session, session: CheckoutSession, on_paid: OnPaid) -> str:
    """Write down what Stripe says about a payment page, and return what that changed.

    The webhook, the shopper coming back and the expiry job may all bring the same news,
    even at the same time. Only the first one changes anything.
    """
    order_id = (
        db.query(Order.id).filter(Order.public_code == session.order_code).scalar()
        if session.paid
        else None
    )
    order = lock_order(db, order_id) if order_id is not None else None
    if order is None:
        db.commit()
        return "ignored"

    payment = next(
        (p for p in order.payments if p.provider_transaction_id == session.id), None
    )
    if payment is None:
        payment = Payment(
            order=order, provider=_PROVIDER, provider_transaction_id=session.id
        )
        db.add(payment)
    elif payment.status not in ("pending", "cancelled", "expired"):
        db.commit()
        return "already_processed"

    now = datetime.now(timezone.utc)
    payment.amount = session.amount
    payment.currency = session.currency.upper()
    if (session.amount, session.currency) != (to_vnd_amount(order.total_amount), "vnd"):
        result = "amount_mismatch"
    elif order.status != OrderStatus.PENDING.value:
        result = "late_payment"
    else:
        # Also after the deadline: until the order expires, the stock is still held for it.
        result = "success"
        record_paid(db, order, payment, now)
    if result != "success":
        # The order stays as it is, and an admin decides what to do with the money.
        payment.status = result
        payment.paid_at = now
    db.commit()
    invalidate_dashboard_cache()
    if result == "success":
        on_paid(order_id)
    return result


def process_stripe_webhook(
    db: Session,
    gateway: PaymentGateway,
    payload: bytes,
    signature: str | None,
    on_paid: OnPaid,
) -> StripeWebhookResponse:
    """Stripe only knocks here. What counts is what it answers when the shop asks."""
    session_id = gateway.completed_session_id(payload, signature)
    session = gateway.get_session(session_id) if session_id else None
    return StripeWebhookResponse(
        status=record_payment(db, session, on_paid) if session else "ignored"
    )


def order_payment(
    db: Session,
    gateway: PaymentGateway,
    public_code: str,
    user: User,
    on_paid: OnPaid,
) -> OrderPaymentResponse:
    """The payment as Stripe sees it now, and where to pay while that is possible."""
    order = db.query(Order).filter(Order.public_code == public_code).first()
    if order is None:
        raise OrderNotFoundError("Order not found")
    if user.role != "admin" and order.user_id != user.id:
        raise ForbiddenError("You do not have permission to pay for this order")

    now = datetime.now(timezone.utc)
    checkout_url = None
    if (
        order.payment_method == OrderPaymentMethod.STRIPE.value
        and order.status == OrderStatus.PENDING.value
    ):
        if payment := _open_payment(order):
            session_id = payment.provider_transaction_id
            db.commit()
            session = gateway.get_session(session_id)
            if session is not None:
                record_payment(db, session, on_paid)
                if awaiting_card_payment(order, now):
                    checkout_url = session.url
        elif awaiting_card_payment(order, now):
            checkout_url = open_payment_page(db, gateway, order)
    return OrderPaymentResponse(
        status=order.status,
        payment_status=payment_status(order),
        checkout_url=checkout_url,
    )


def release_payment(
    db: Session, gateway: PaymentGateway, order: Order, *, may_refund: bool
) -> None:
    """Settle the money of a card order that is about to be cancelled.

    An unpaid page is closed, so nobody can pay on it any more; a payment is returned.
    Raises if Stripe did not do that, and the order must then stay as it is.
    """
    payment = next((p for p in order.payments if p.status in ("pending", "paid")), None)
    if payment is None:
        return
    payment_id, session_id = payment.id, payment.provider_transaction_id
    paid, order_code = payment.status == "paid", order.public_code
    db.commit()
    if not paid:
        session = gateway.close_session(session_id)
        if session is None:
            _set_status(db, payment_id, "cancelled", was=("pending",))
            return
        if not session.paid:
            raise ConflictError(
                "A payment for this order is going through. Try again in a minute.",
                code="card_payment_open",
            )
    if not may_refund:
        raise ConflictError(
            "This order has just been paid, so it can no longer be cancelled here.",
            code="order_already_paid",
        )
    gateway.refund(session_id, order_code)
    _set_status(db, payment_id, "refunded", was=("pending", "paid"))


def close_overdue_pages(
    db: Session, gateway: PaymentGateway, on_paid: OnPaid, now: datetime
) -> None:
    """Close the payment pages of orders past their deadline, so that the orders can expire.

    Whoever paid at the last moment keeps the order. While Stripe cannot be asked, the
    row stays "pending" and the order waits for the next run.
    """
    overdue = (
        db.query(Payment.id, Payment.provider_transaction_id, Order.expires_at)
        .join(Payment.order)
        .filter(
            Payment.provider == _PROVIDER,
            Payment.status == "pending",
            Order.status == OrderStatus.PENDING.value,
            Order.expires_at <= now,
        )
        .order_by(Order.expires_at, Payment.id)
        .all()
    )
    db.commit()
    stripe_answers = True
    for payment_id, session_id, deadline in overdue:
        session = None
        if stripe_answers:
            try:
                session = gateway.close_session(session_id)
            except PaymentUnavailable:
                # Every try can take half a minute, and other orders are waiting.
                stripe_answers = False
        waited_enough = now >= deadline.replace(tzinfo=timezone.utc) + _WAIT_FOR_STRIPE
        try:
            if session is not None:
                record_payment(db, session, on_paid)
            elif stripe_answers or waited_enough:
                _set_status(db, payment_id, "expired", was=("pending",))
        except Exception:
            db.rollback()
            logger.exception("Could not settle payment page %s", session_id)


def list_late_payments(
    db: Session, limit: int, offset: int
) -> Page[LatePaymentResponse]:
    """Money that settled no order. "duplicate_payment" is only on old bank transfers."""
    query = (
        db.query(Payment, Order)
        .join(Payment.order)
        .filter(
            Payment.status.in_(("late_payment", "duplicate_payment", "amount_mismatch"))
        )
    )
    rows = query.order_by(Payment.id.desc()).offset(offset).limit(limit).all()
    return Page(
        items=[
            LatePaymentResponse(
                id=payment.id,
                order_id=payment.order_id,
                provider=payment.provider,
                provider_transaction_id=payment.provider_transaction_id,
                amount=payment.amount,
                currency=payment.currency,
                status=payment.status,
                paid_at=payment.paid_at,
                created_at=payment.created_at,
                order_status=order.status,
                customer_name=order.customer_name,
                customer_phone=order.customer_phone,
            )
            for payment, order in rows
        ],
        total=query.count(),
        limit=limit,
        offset=offset,
    )


def _open_payment(order: Order) -> Payment | None:
    """The row of the page that can still take money. A card order has one page at most."""
    return next((p for p in order.payments if p.status == "pending"), None)


def _set_status(
    db: Session, payment_id: int, status: str, *, was: tuple[str, ...]
) -> None:
    # Compared and changed in one statement: the webhook may be recording this payment.
    db.query(Payment).filter(Payment.id == payment_id, Payment.status.in_(was)).update(
        {Payment.status: status}, synchronize_session=False
    )
    db.commit()


def _session_request(order: Order) -> SessionRequest:
    # Only what is stored with the order and never changes: Stripe refuses to repeat an
    # answer when the details differ. Nothing about the shopper is sent.
    items = ", ".join(
        f"{item.quantity} x {item.product_name} ({item.color_name}, {item.size})"
        for item in sorted(order.items, key=lambda item: item.id)
    )
    return SessionRequest(
        order_code=order.public_code,
        title=f"TrueLook order #{order.id}",
        description=items[:500],
        amount=to_vnd_amount(order.total_amount),
        expires_at=order.expires_at.replace(tzinfo=timezone.utc)
        + _PAGE_OUTLIVES_DEADLINE,
        return_url=(
            f"{get_settings().storefront_url}/store/orders/{order.public_code}"
        ),
    )


def _close_quietly(gateway: PaymentGateway, session_id: str) -> None:
    try:
        gateway.close_session(session_id)
    except PaymentUnavailable:
        # Its address was given to nobody, and Stripe closes it by itself later.
        logger.warning("Left an unused payment page open: %s", session_id)
