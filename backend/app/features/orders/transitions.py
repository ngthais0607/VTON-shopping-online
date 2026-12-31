import logging
from datetime import datetime

from sqlalchemy.orm import Session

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


def _record_paid(
    db: Session,
    order: Order,
    provider: str,
    transaction_id: str | None,
    now: datetime,
) -> None:
    """Transition and record a receipt in the caller's locked transaction."""
    if is_order_paid(order):
        raise InvalidOrderTransition("Order is already paid")
    if (
        order.payment_method == OrderPaymentMethod.VIETQR.value
        and order.status == OrderStatus.PENDING.value
        and payment_deadline_passed(order, now)
    ):
        raise InvalidOrderTransition("The VietQR payment deadline has passed")
    apply_order_transition(order, OrderStatus.PAID, now)
    db.add(
        Payment(
            order=order,
            provider=provider,
            provider_transaction_id=transaction_id,
            amount=order.total_amount,
            currency=order.currency,
            status="paid",
            paid_at=order.paid_at,
        )
    )
