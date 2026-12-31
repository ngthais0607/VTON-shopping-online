"""Notification use cases invoked by ARQ entry points."""

import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy.orm import Session

from app.features.orders.constants import OrderPaymentMethod, OrderStatus
from app.features.orders.model import Order
from app.features.users.model import User
from app.integrations.email import EmailSender
from app.integrations.vietqr import to_vnd_amount

logger = logging.getLogger(__name__)

_VIETNAM = timezone(timedelta(hours=7))  # no daylight saving time

# The words the shop's order pages use (frontend/lib/order-status.ts).
_STATUS_LABELS = {
    OrderStatus.PENDING: "Awaiting Payment",
    OrderStatus.CONFIRMED: "COD Confirmed",
    OrderStatus.PAID: "Paid",
    OrderStatus.SHIPPED: "Shipped",
    OrderStatus.DELIVERED: "Delivered",
    OrderStatus.CANCELLED: "Cancelled",
    OrderStatus.EXPIRED: "Expired",
}


def _vietnam_time(stored: datetime) -> str:
    # The database keeps UTC without an offset.
    local = stored.replace(tzinfo=timezone.utc).astimezone(_VIETNAM)
    return f"{local:%d/%m/%Y %H:%M}"


def _money(amount: Decimal, currency: str) -> str:
    if currency == "VND":
        return f"{to_vnd_amount(amount):,} ₫".replace(",", ".")
    return f"{amount:,.2f} {currency}"


def _order_recipient(db: Session, order_id: int) -> tuple[Order, User] | None:
    order = db.get(Order, order_id)
    if order is None:
        logger.warning("Notification order missing order_id=%s", order_id)
        return None
    user = db.get(User, order.user_id) if order.user_id is not None else None
    if user is None or not user.email:
        logger.warning(
            "Notification user or email missing order_id=%s user_id=%s",
            order_id,
            order.user_id,
        )
        return None
    return order, user


async def send_order_confirmation_email(
    db: Session, order_id: int, sender: EmailSender
) -> None:
    found = _order_recipient(db, order_id)
    if found is None:
        return
    order, user = found
    product_name = (
        ", ".join(f"{it.product_name} x{it.quantity}" for it in order.items)
        if getattr(order, "items", None)
        else order.product_name
    )
    quantity = (
        sum(it.quantity for it in order.items)
        if getattr(order, "items", None)
        else order.quantity
    )
    await sender.send(
        subject=f"Order confirmation #{order.id} - TrueLook",
        recipient=user.email,
        template_name="order_confirmation.html",
        context={
            "order_id": order.id,
            "user_name": user.full_name or "there",
            "product_name": product_name,
            "quantity": quantity,
            "total": _money(order.total_amount, order.currency),
            "status": _STATUS_LABELS[OrderStatus(order.status)],
            # Payment instructions only for an order that is still waiting for payment:
            # it may have moved on while this email was queued.
            "transfer_deadline": _vietnam_time(order.expires_at)
            if order.payment_method == OrderPaymentMethod.VIETQR.value
            and order.status == OrderStatus.PENDING.value
            and order.expires_at
            else None,
            "pay_on_delivery": order.payment_method == OrderPaymentMethod.COD.value
            and order.status == OrderStatus.CONFIRMED.value,
        },
    )


async def send_payment_received_email(
    db: Session, order_id: int, sender: EmailSender
) -> None:
    found = _order_recipient(db, order_id)
    if found is None:
        return
    order, user = found
    await sender.send(
        subject=f"Payment received for order #{order.id} - TrueLook",
        recipient=user.email,
        template_name="payment_received.html",
        context={
            "order_id": order.id,
            "user_name": user.full_name or "there",
            "amount": _money(order.total_amount, order.currency),
            # A COD payment is often recorded once the parcel is out or delivered.
            "status": order.status,
        },
    )


async def send_welcome_email(db: Session, user_id: int, sender: EmailSender) -> None:
    user = db.get(User, user_id)
    if user is None or not user.email:
        logger.warning("Welcome email user or email missing user_id=%s", user_id)
        return
    await sender.send(
        subject="Welcome to TrueLook!",
        recipient=user.email,
        template_name="welcome.html",
        context={"user_name": user.full_name or user.email},
    )
