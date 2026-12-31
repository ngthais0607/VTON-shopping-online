import logging
from datetime import datetime

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import set_committed_value

from app.features.orders.constants import OrderPaymentMethod, OrderStatus
from app.features.orders.domain import (
    InvalidOrderTransition,
    apply_order_transition,
    is_order_paid,
    payment_deadline_passed,
)
from app.features.orders.model import Order, OrderItem, Payment
from app.features.products.variant_model import ProductVariant

logger = logging.getLogger(__name__)


def _lock_variants(db: Session, variant_ids: set[int]) -> dict[int, ProductVariant]:
    if not variant_ids:
        return {}
    # Checkout, status updates and product edits lock inventory in ID order.
    variants = (
        db.query(ProductVariant)
        .filter(ProductVariant.id.in_(sorted(variant_ids)))
        .order_by(ProductVariant.id)
        .populate_existing()
        .with_for_update()
        .all()
    )
    return {variant.id: variant for variant in variants}


def _resolve_and_lock_order_inventory(
    db: Session, order_ids: list[int] | set[int]
) -> dict[int, ProductVariant]:
    items = db.query(OrderItem).filter(OrderItem.order_id.in_(order_ids)).all()
    variant_ids: set[int] = set()

    for item in items:
        if item.variant_id is None:
            raise RuntimeError(f"Order item {item.id} has no variant_id")
        variant_ids.add(item.variant_id)

    locked = _lock_variants(db, variant_ids)
    if len(locked) != len(variant_ids):
        raise RuntimeError("Order references missing inventory")
    return locked


def lock_order(
    db: Session, order_id: int, *, skip_locked: bool = False
) -> Order | None:
    """Lock an order for a status change, with its stock and payments as they are now.

    Stock comes first, then the order: every status change takes them in this order.
    """
    variants = _resolve_and_lock_order_inventory(db, [order_id])
    order = (
        db.query(Order)
        .filter(Order.id == order_id)
        .populate_existing()
        .with_for_update(skip_locked=skip_locked)
        .first()
    )
    if order is None:
        return None
    for item in order.items:
        # Held by the item, or a later plain read could bring back older counters.
        item.variant = variants[item.variant_id]
    if order.payment_method == OrderPaymentMethod.STRIPE.value:
        # A plain read shows the payments as they were when this transaction began.
        # Only card orders have one at this point: for the others this would lock the gap
        # where new payments go, and two orders being paid would wait for each other.
        payments = (
            db.query(Payment)
            .filter(Payment.order_id == order.id)
            .order_by(Payment.id)
            .populate_existing()
            .with_for_update()
            .all()
        )
        set_committed_value(order, "payments", payments)
    return order


def record_paid(db: Session, order: Order, payment: Payment, now: datetime) -> None:
    """Settle a locked order with this payment, in the caller's transaction."""
    if is_order_paid(order):
        raise InvalidOrderTransition("Order is already paid")
    if (
        order.payment_method == OrderPaymentMethod.VIETQR.value
        and order.status == OrderStatus.PENDING.value
        and payment_deadline_passed(order, now)
    ):
        raise InvalidOrderTransition("The payment deadline has passed")
    apply_order_transition(order, OrderStatus.PAID, now)
    payment.status = "paid"
    payment.paid_at = order.paid_at
    payment.order = order
    db.add(payment)
