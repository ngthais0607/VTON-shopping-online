import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256

from fastapi import BackgroundTasks
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, load_only, selectinload

from app.core.config import get_settings
from app.core.errors import (
    BusinessRuleError,
    ConflictError,
    ForbiddenError,
    ResourceNotFoundError,
    TooManyRequestsError,
)
from app.core.schemas import Page
from app.features.categories.model import Category
from app.features.dashboard.service import invalidate_dashboard_cache
from app.features.orders.constants import OrderPaymentMethod, OrderStatus
from app.features.orders.domain import (
    CUSTOMER_CANCELLABLE,
    aggregate_cart_items,
    apply_order_transition,
    available_stock,
    is_order_paid,
    payment_deadline_passed,
)
from app.features.orders.model import Order, OrderCheckoutRequest, OrderItem
from app.features.orders.presenters import (  # noqa: F401  (re-exported)
    _build_public_tracking_response,
    _vietqr_response,
    order_to_response,
)
from app.features.orders.schemas import (
    CartItemRequest,
    CheckoutCommand,
    CheckoutResponse,
    OrderResponse,
    PublicTrackingResponse,
)
from app.features.orders.transitions import (  # noqa: F401  (re-exported)
    _lock_variants,
    _record_paid,
    _resolve_and_lock_order_inventory,
)
from app.features.orders.vietqr_memo import (  # noqa: F401  (re-exported)
    _ANY_PREFIX_REGEX,
    _MEMO_TOKEN_REGEX,
    generate_order_payment_memo,
    parse_order_ids_from_memo,
)
from app.features.orders.webhook import (  # noqa: F401  (re-exported)
    _is_payment_transaction_uniqueness_error,
    list_late_payments,
    process_vietqr_webhook,
)
from app.features.products.model import Product
from app.features.users.model import User
from app.integrations.queue import TaskQueue
from app.integrations.vietqr import to_vnd_amount

logger = logging.getLogger(__name__)


# Unpaid VietQR orders hold reserved stock until they expire, so one shopper may only
# have a few open at a time.
MAX_OPEN_PENDING_ORDERS = 5
# Orders, item subtotals and receipts use NUMERIC(12, 2).
MAX_CHECKOUT_AMOUNT = Decimal("9999999999.99")


class ProductNotFoundError(ResourceNotFoundError):
    code = "product_not_found"


class OrderNotFoundError(ResourceNotFoundError):
    code = "order_not_found"


class InsufficientStockError(ConflictError):
    code = "insufficient_stock"


async def _enqueue_best_effort(queue: TaskQueue, task_name: str, order_id: int) -> None:
    try:
        await queue.enqueue(task_name, order_id)
    except Exception as exc:
        logger.error(
            "Failed to enqueue email task %s for order %s: %s",
            task_name,
            order_id,
            exc,
            extra={
                "order_id": order_id,
                "task_name": task_name,
                "error": str(exc),
            },
            exc_info=True,
        )


def demo_auto_pay_delay() -> int | None:
    """Seconds before a demo order is auto-paid, or None when disabled."""
    settings = get_settings()
    if settings.app_env == "production" or settings.demo_auto_pay_seconds <= 0:
        return None
    return settings.demo_auto_pay_seconds


async def _enqueue_demo_auto_pay(queue: TaskQueue, order_id: int, delay: int) -> None:
    try:
        await queue.enqueue("demo_auto_pay_order_task", order_id, defer_seconds=delay)
    except Exception:
        logger.exception("Failed to schedule demo auto-pay for order %s", order_id)


def _dispatch_email(
    queue: TaskQueue,
    task_name: str,
    order_id: int,
    background_tasks: BackgroundTasks,
) -> None:
    background_tasks.add_task(_enqueue_best_effort, queue, task_name, order_id)


def _claim_checkout(
    db: Session, user_id: int, key: str, command: CheckoutCommand
) -> OrderCheckoutRequest:
    # Hash the key too so a case-insensitive database collation cannot merge keys.
    key_digest = sha256(key.encode()).hexdigest()
    payload_digest = sha256(command.model_dump_json().encode()).hexdigest()
    identity = (user_id, key_digest)
    existing = db.get(OrderCheckoutRequest, identity)
    if existing is None:
        claim = OrderCheckoutRequest(
            user_id=user_id, key_digest=key_digest, payload_digest=payload_digest
        )
        db.add(claim)
        try:
            db.flush()
            return claim
        except IntegrityError:
            # Authentication may already have established a REPEATABLE READ
            # snapshot before a concurrent checkout committed. Read afresh.
            db.rollback()
            existing = db.get(OrderCheckoutRequest, identity)
            if existing is None:
                raise
    if existing.payload_digest != payload_digest or existing.order_id is None:
        raise ConflictError(
            "This checkout key was already used for another request.",
            code="idempotency_key_conflict",
        )
    return existing


def _checkout_response(order: Order, now: datetime) -> CheckoutResponse:
    response = CheckoutResponse(
        message="Checkout created successfully",
        orders=[order_to_response(order)],
        total_amount=order.total_amount,
        payment_method=order.payment_method,
    )
    if (
        order.payment_method == OrderPaymentMethod.VIETQR.value
        and order.status == OrderStatus.PENDING.value
        and not is_order_paid(order)
        and not payment_deadline_passed(order, now)
    ):
        response.vietqr = _vietqr_response(order)
    return response


def checkout_cart(
    db: Session,
    user: User,
    command: CheckoutCommand,
    queue: TaskQueue,
    background_tasks: BackgroundTasks,
    now: datetime | None = None,
    idempotency_key: str | None = None,
) -> CheckoutResponse:
    variant_quantities = aggregate_cart_items(command.items)

    variant_ids = sorted(variant_quantities)
    by_variant_id = _lock_variants(db, set(variant_ids))
    claim = None
    if idempotency_key is not None:
        # Lock inventory before the buyer, as with ordinary VietQR checkout.
        # A replay must succeed even when the first order took the last unit.
        db.query(User.id).filter(User.id == user.id).with_for_update().one()
        claim = _claim_checkout(db, user.id, idempotency_key, command)
        if claim.order_id is not None:
            order = (
                db.query(Order)
                .filter(Order.id == claim.order_id, Order.user_id == user.id)
                .populate_existing()
                .with_for_update(read=True)
                .one_or_none()
            )
            if order is None:
                raise OrderNotFoundError("Order not found")
            return _checkout_response(order, now or datetime.now(timezone.utc))

    for vid in variant_ids:
        variant = by_variant_id.get(vid)
        if variant is None or not variant.is_active:
            raise ProductNotFoundError(f"Product variant ID {vid} not found")

    # Lock parents only after all variants, in the same order as product edits.
    product_ids = sorted({v.product_id for v in by_variant_id.values()})
    products = (
        db.query(Product)
        .options(load_only(Product.id, Product.name, Product.price, Product.currency))
        .filter(
            Product.id.in_(product_ids),
            Product.is_deleted.is_(False),
            Product.is_active.is_(True),
            Product.category_id.is_(None)
            | Product.category.has(Category.is_deleted.is_(False)),
        )
        .order_by(Product.id)
        .populate_existing()
        .with_for_update(read=True)
        .all()
    )
    by_product_id = {product.id: product for product in products}
    for vid in variant_ids:
        variant = by_variant_id[vid]
        parent_product = by_product_id.get(variant.product_id)
        if parent_product is None:
            raise ProductNotFoundError(
                f"Product for variant ID {vid} not found or inactive"
            )

        quantity = variant_quantities[vid]
        available = available_stock(variant)
        if available < quantity:
            raise InsufficientStockError(
                f"Not enough stock available for variant '{variant.sku}' of product '{parent_product.name}'. "
                f"Requested: {quantity}, Available: {available}"
            )

    # Check every quote against the locked rows, including duplicate cart lines.
    prices = {
        vid: v.price if v.price is not None else by_product_id[v.product_id].price
        for vid, v in by_variant_id.items()
    }
    for line in command.items:
        product = by_product_id[by_variant_id[line.variant_id].product_id]
        if (
            line.expected_unit_price is not None
            and line.expected_unit_price != prices[line.variant_id]
        ) or (
            line.expected_currency is not None
            and line.expected_currency.upper() != product.currency.upper()
        ):
            raise ConflictError(
                "A price or currency changed. Review your cart before ordering.",
                code="cart_price_changed",
            )

    currencies = {product.currency.upper() for product in products}
    if len(currencies) != 1:
        raise BusinessRuleError(
            "Cart must use one currency", code="mixed_cart_currency"
        )
    currency = currencies.pop()
    if command.payment_method == OrderPaymentMethod.VIETQR and currency != "VND":
        raise BusinessRuleError(
            "VietQR requires VND", code="unsupported_payment_currency"
        )

    is_vietqr = command.payment_method == OrderPaymentMethod.VIETQR
    total_amount = sum(prices[vid] * qty for vid, qty in variant_quantities.items())
    if total_amount > MAX_CHECKOUT_AMOUNT:
        raise BusinessRuleError(
            "Order total exceeds the supported amount", code="order_total_too_large"
        )
    if is_vietqr and not 1 <= to_vnd_amount(total_amount) <= MAX_CHECKOUT_AMOUNT:
        # The rounded QR amount must be accepted by the webhook too.
        raise BusinessRuleError(
            "Order total cannot be paid with VietQR", code="invalid_vietqr_amount"
        )
    if is_vietqr and claim is None:
        # Serialize competing carts for the same buyer, even for disjoint items.
        db.query(User.id).filter(User.id == user.id).with_for_update().one()

    settings = get_settings()
    checkout_time = now or datetime.now(timezone.utc)
    if checkout_time.tzinfo is None:
        checkout_time = checkout_time.replace(tzinfo=timezone.utc)

    order = Order(
        user_id=user.id,
        product_id=None,
        product_name=None,
        unit_price=None,
        quantity=None,
        total_amount=total_amount,
        currency=currency,
        status=OrderStatus.PENDING.value if is_vietqr else OrderStatus.CONFIRMED.value,
        customer_name=command.customer_name,
        customer_phone=command.customer_phone,
        shipping_address=command.shipping_address,
        notes=command.notes,
        payment_method=command.payment_method.value,
        expires_at=checkout_time + timedelta(minutes=settings.order_expire_minutes)
        if is_vietqr
        else None,
    )
    db.add(order)
    db.flush()
    if claim is not None:
        claim.order_id = order.id

    if is_vietqr:
        # A locking read sees the last commit even under REPEATABLE READ.
        # Insert our uncommitted row first so independent first-time buyers
        # never both lock an empty index gap before attempting their inserts.
        pending = (
            db.query(Order.id)
            .filter(Order.user_id == user.id, Order.status == OrderStatus.PENDING.value)
            .limit(MAX_OPEN_PENDING_ORDERS + 1)
            .with_for_update(read=True)
            .all()
        )
        if len(pending) > MAX_OPEN_PENDING_ORDERS:
            db.rollback()
            raise TooManyRequestsError(
                "Too many unpaid orders. Pay or cancel one before placing another.",
                code="too_many_pending_orders",
            )

    for vid, qty in variant_quantities.items():
        v = by_variant_id[vid]
        v.reserved_quantity += qty
        prod = by_product_id[v.product_id]
        price = prices[vid]
        item_subtotal = Decimal(str(price)) * qty
        item = OrderItem(
            order_id=order.id,
            product_id=prod.id,
            product_name=prod.name,
            unit_price=price,
            quantity=qty,
            subtotal=item_subtotal,
            variant_id=v.id,
            sku=v.sku,
            size=v.size,
            color_name=v.color_name,
        )
        db.add(item)
        order.items.append(item)

    db.commit()
    db.refresh(order)
    invalidate_dashboard_cache()

    _dispatch_email(
        queue,
        "send_order_confirmation_email_task",
        order.id,
        background_tasks=background_tasks,
    )

    if is_vietqr and (delay := demo_auto_pay_delay()) is not None:
        background_tasks.add_task(_enqueue_demo_auto_pay, queue, order.id, delay)

    return _checkout_response(order, checkout_time)


# Alias for centralized interface
create_checkout = checkout_cart


def reorder_order(
    db: Session,
    public_code: str,
    user: User,
    queue: TaskQueue,
    background_tasks: BackgroundTasks,
) -> CheckoutResponse:
    """Place a brand-new VietQR order from an expired or cancelled one.

    Goes through checkout_cart, so price, stock and locking are re-checked.
    """
    order = db.query(Order).filter(Order.public_code == public_code).first()
    if order is None:
        raise OrderNotFoundError("Order not found")
    if user.role != "admin" and order.user_id != user.id:
        raise ForbiddenError("You do not have permission to reorder this order")
    if order.status not in (OrderStatus.EXPIRED.value, OrderStatus.CANCELLED.value):
        raise BusinessRuleError(
            "Only expired or cancelled orders can be ordered again",
            code="order_not_reorderable",
        )
    if not order.items or any(item.variant_id is None for item in order.items):
        raise BusinessRuleError(
            "This order cannot be reordered", code="order_not_reorderable"
        )
    try:
        command = CheckoutCommand(
            items=[
                CartItemRequest(variant_id=item.variant_id, quantity=item.quantity)
                for item in order.items
            ],
            customer_name=order.customer_name,
            customer_phone=order.customer_phone,
            shipping_address=order.shipping_address,
            notes=order.notes,
            payment_method=OrderPaymentMethod.VIETQR,
        )
    except ValidationError as exc:
        # Historical orders may contain quantities or contact details no longer valid.
        raise BusinessRuleError(
            "This order no longer meets checkout requirements. Create a new cart.",
            code="order_not_reorderable",
        ) from exc
    # The new order belongs to the original customer even when an admin reorders.
    owner = user if order.user_id == user.id else db.get(User, order.user_id)
    if owner is None or owner.is_deleted:
        raise BusinessRuleError(
            "This order cannot be reordered", code="order_not_reorderable"
        )
    return checkout_cart(db, owner, command, queue, background_tasks=background_tasks)


def list_orders(db: Session, limit: int, offset: int) -> Page[OrderResponse]:
    total = db.query(Order).count()
    orders = (
        db.query(Order)
        .options(selectinload(Order.items), selectinload(Order.payments))
        .order_by(Order.created_at.desc(), Order.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return Page(
        items=[order_to_response(order) for order in orders],
        total=total,
        limit=limit,
        offset=offset,
    )


def get_order_for_user(db: Session, order_id: int, user: User) -> OrderResponse:
    order = db.get(Order, order_id)
    if order is None or (user.role != "admin" and order.user_id != user.id):
        raise OrderNotFoundError("Order not found")
    return order_to_response(order)


def change_order_status(
    db: Session,
    order_id: int,
    new_status: OrderStatus,
    queue: TaskQueue,
    background_tasks: BackgroundTasks,
    allowed_from: set[OrderStatus] | None = None,
) -> OrderResponse:
    order_exists = db.query(Order.id).filter(Order.id == order_id).scalar()
    if order_exists is None:
        raise OrderNotFoundError("Order not found")

    # 1. Lock inventory FIRST
    locked_variants = _resolve_and_lock_order_inventory(db, [order_id])

    # 2. Lock order row NEXT
    order = (
        db.query(Order)
        .filter(Order.id == order_id)
        .populate_existing()
        .with_for_update()
        .first()
    )
    if order is None:
        raise OrderNotFoundError("Order not found")

    if allowed_from is not None and OrderStatus(order.status) not in allowed_from:
        raise BusinessRuleError(
            "Order cannot be cancelled by customers in its current state",
            code="order_not_cancellable",
        )

    for item in order.items:
        if item.variant_id:
            item.variant = locked_variants.get(item.variant_id)

    if new_status == OrderStatus.PAID:
        provider = (
            "cod" if order.payment_method == OrderPaymentMethod.COD.value else "manual"
        )
        _record_paid(db, order, provider, None, datetime.now(timezone.utc))
    else:
        apply_order_transition(order, new_status)
    db.commit()
    db.refresh(order)
    invalidate_dashboard_cache()
    if new_status == OrderStatus.PAID:
        _dispatch_email(
            queue,
            "send_payment_received_email_task",
            order.id,
            background_tasks=background_tasks,
        )
    return order_to_response(order)


def mark_paid(
    db: Session,
    order_id: int,
    queue: TaskQueue,
    background_tasks: BackgroundTasks,
) -> OrderResponse:
    return change_order_status(
        db, order_id, OrderStatus.PAID, queue, background_tasks=background_tasks
    )


def cancel_order(
    db: Session,
    order_id: int,
    queue: TaskQueue,
    background_tasks: BackgroundTasks,
) -> OrderResponse:
    return change_order_status(
        db, order_id, OrderStatus.CANCELLED, queue, background_tasks=background_tasks
    )


def cancel_customer_order(
    db: Session,
    order_id: int,
    user: User,
    queue: TaskQueue,
    background_tasks: BackgroundTasks,
) -> OrderResponse:
    order = db.get(Order, order_id)
    if order is None:
        raise OrderNotFoundError("Order not found")
    if user.role != "admin" and order.user_id != user.id:
        raise ForbiddenError("You do not have permission to cancel this order")
    allowed_from = (
        None
        if user.role == "admin"
        else CUSTOMER_CANCELLABLE.get(OrderPaymentMethod(order.payment_method), set())
    )
    return change_order_status(
        db,
        order_id,
        OrderStatus.CANCELLED,
        queue,
        background_tasks=background_tasks,
        allowed_from=allowed_from,
    )


def expire_order(
    db: Session,
    order_id: int,
    queue: TaskQueue,
    background_tasks: BackgroundTasks,
) -> OrderResponse:
    return change_order_status(
        db, order_id, OrderStatus.EXPIRED, queue, background_tasks=background_tasks
    )


def confirm_cod(
    db: Session,
    order_id: int,
    queue: TaskQueue,
    background_tasks: BackgroundTasks,
) -> OrderResponse:
    return change_order_status(
        db, order_id, OrderStatus.CONFIRMED, queue, background_tasks=background_tasks
    )


def list_user_orders(
    db: Session,
    user_id: int,
    current_user: User,
    limit: int = 10,
    offset: int = 0,
) -> Page[OrderResponse]:
    if current_user.role != "admin" and current_user.id != user_id:
        raise ForbiddenError("You do not have permission to access these orders")
    base_query = db.query(Order).filter(Order.user_id == user_id)
    total = base_query.count()
    orders = (
        base_query.options(selectinload(Order.items), selectinload(Order.payments))
        .order_by(Order.created_at.desc(), Order.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return Page(
        items=[order_to_response(order) for order in orders],
        total=total,
        limit=limit,
        offset=offset,
    )


def track_order_by_public_code(db: Session, public_code: str) -> PublicTrackingResponse:
    order = db.query(Order).filter(Order.public_code == public_code).first()
    if order is None:
        raise OrderNotFoundError("Order not found")
    return _build_public_tracking_response(order)


def _expire_overdue_order(db: Session, order_id: int, now: datetime) -> bool:
    # Inventory first, then the order row, like every other status change.
    locked_variants = _resolve_and_lock_order_inventory(db, [order_id])
    supports_skip_locked = bool(
        db.bind and db.bind.dialect.name in ("mysql", "mariadb")
    )
    order = (
        db.query(Order)
        .filter(Order.id == order_id)
        .populate_existing()
        .with_for_update(skip_locked=supports_skip_locked)
        .first()
    )
    # It may have been paid, cancelled or extended since the job listed it.
    if (
        order is None
        or order.status != OrderStatus.PENDING.value
        or order.payment_method != OrderPaymentMethod.VIETQR.value
        or not payment_deadline_passed(order, now)
    ):
        return False

    for item in order.items:
        if item.variant_id:
            item.variant = locked_variants.get(item.variant_id)

    apply_order_transition(order, OrderStatus.EXPIRED, now)
    return True


def expire_pending_orders(db: Session, now: datetime | None = None) -> int:
    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=timezone.utc)
    overdue = (
        db.query(Order.id)
        .filter(
            Order.status == OrderStatus.PENDING.value,
            Order.payment_method == OrderPaymentMethod.VIETQR.value,
            Order.expires_at <= current_time,
        )
        .order_by(Order.id)
        .all()
    )

    expired_count = 0
    for (order_id,) in overdue:
        # One transaction per order: an order with inconsistent data must not keep the
        # others from releasing their stock.
        try:
            expired = _expire_overdue_order(db, order_id, current_time)
            db.commit()  # also releases the locks of an order that was skipped
        except Exception:
            db.rollback()
            logger.exception("Could not expire order id=%s", order_id)
            continue
        expired_count += expired
    if expired_count:
        invalidate_dashboard_cache()
    return expired_count
