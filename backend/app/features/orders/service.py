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
from app.core.money import to_vnd_amount
from app.core.schemas import Page
from app.features.categories.model import Category
from app.features.dashboard.service import invalidate_dashboard_cache
from app.features.orders.constants import OrderPaymentMethod, OrderStatus
from app.features.orders.domain import (
    CUSTOMER_CANCELLABLE,
    OrderNotFoundError,
    aggregate_cart_items,
    apply_order_transition,
    available_stock,
    awaiting_card_payment,
    payment_deadline_passed,
    require_transition,
)
from app.features.orders.model import (
    Order,
    OrderCheckoutRequest,
    OrderItem,
    Payment,
)
from app.features.orders.payments import (
    MAX_CARD_AMOUNT,
    MIN_CARD_AMOUNT,
    OnPaid,
    close_overdue_pages,
    open_payment_page,
    release_payment,
)
from app.features.orders.presenters import (
    _build_public_tracking_response,
    order_to_response,
)
from app.features.orders.schemas import (
    CartItemRequest,
    CheckoutCommand,
    CheckoutResponse,
    OrderResponse,
    PublicTrackingResponse,
)
from app.features.orders.transitions import (
    _lock_variants,
    lock_order,
    record_paid,
)
from app.features.products.model import Product
from app.features.users.model import User
from app.integrations.queue import TaskQueue
from app.integrations.stripe_checkout import PaymentGateway, PaymentUnavailable

logger = logging.getLogger(__name__)


# Unpaid orders hold stock until they expire, so one shopper may only have a few.
MAX_OPEN_PENDING_ORDERS = 5
# Orders, item subtotals and receipts use NUMERIC(12, 2).
MAX_CHECKOUT_AMOUNT = Decimal("9999999999.99")


class ProductNotFoundError(ResourceNotFoundError):
    code = "product_not_found"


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


def _checkout_response(
    db: Session, gateway: PaymentGateway, order: Order, now: datetime
) -> CheckoutResponse:
    # First, because the order can change while Stripe answers.
    checkout_url = None
    if awaiting_card_payment(order, now):
        try:
            checkout_url = open_payment_page(db, gateway, order)
        except PaymentUnavailable:
            pass  # the order is placed, and its page lets the shopper pay later
    return CheckoutResponse(
        message="Checkout created successfully",
        orders=[order_to_response(order)],
        total_amount=order.total_amount,
        payment_method=order.payment_method,
        checkout_url=checkout_url,
    )


def checkout_cart(
    db: Session,
    user: User,
    command: CheckoutCommand,
    queue: TaskQueue,
    background_tasks: BackgroundTasks,
    *,
    gateway: PaymentGateway,
    now: datetime | None = None,
    idempotency_key: str | None = None,
) -> CheckoutResponse:
    variant_quantities = aggregate_cart_items(command.items)

    variant_ids = sorted(variant_quantities)
    by_variant_id = _lock_variants(db, set(variant_ids))
    claim = None
    if idempotency_key is not None:
        # Lock inventory before the buyer, as below.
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
            return _checkout_response(
                db, gateway, order, now or datetime.now(timezone.utc)
            )

    is_card = command.payment_method == OrderPaymentMethod.STRIPE
    if is_card and not gateway.enabled:
        raise PaymentUnavailable(
            "Card payment is not available right now. Please choose cash on delivery."
        )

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
    if is_card and currency != "VND":
        raise BusinessRuleError(
            "Card payment requires VND", code="unsupported_payment_currency"
        )

    total_amount = sum(prices[vid] * qty for vid, qty in variant_quantities.items())
    if total_amount > MAX_CHECKOUT_AMOUNT:
        raise BusinessRuleError(
            "Order total exceeds the supported amount", code="order_total_too_large"
        )
    if (
        is_card
        and not MIN_CARD_AMOUNT <= to_vnd_amount(total_amount) <= MAX_CARD_AMOUNT
    ):
        raise BusinessRuleError(
            "Cards can pay for orders from 15.000 ₫ to 999.999.999 ₫. "
            "Please choose cash on delivery.",
            code="card_amount_unsupported",
        )
    if is_card and claim is None:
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
        status=OrderStatus.PENDING.value if is_card else OrderStatus.CONFIRMED.value,
        customer_name=command.customer_name,
        customer_phone=command.customer_phone,
        shipping_address=command.shipping_address,
        notes=command.notes,
        payment_method=command.payment_method.value,
        expires_at=checkout_time + timedelta(minutes=settings.order_expire_minutes)
        if is_card
        else None,
    )
    db.add(order)
    db.flush()
    if claim is not None:
        claim.order_id = order.id

    if is_card:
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

    return _checkout_response(db, gateway, order, checkout_time)


def reorder_order(
    db: Session,
    public_code: str,
    user: User,
    queue: TaskQueue,
    background_tasks: BackgroundTasks,
    *,
    gateway: PaymentGateway,
    idempotency_key: str | None = None,
) -> CheckoutResponse:
    """Place a brand-new card order from an expired or cancelled one.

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
            payment_method=OrderPaymentMethod.STRIPE,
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
    return checkout_cart(
        db,
        owner,
        command,
        queue,
        background_tasks=background_tasks,
        gateway=gateway,
        idempotency_key=idempotency_key,
    )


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
    *,
    gateway: PaymentGateway,
    allowed_from: set[OrderStatus] | None = None,
) -> OrderResponse:
    """``allowed_from`` limits what a shopper may cancel. An admin has no such limit."""
    order = db.get(Order, order_id)
    if order is None:
        raise OrderNotFoundError("Order not found")
    if order.payment_method == OrderPaymentMethod.STRIPE.value:
        # A change the shop refuses must not reach the money, so look before asking Stripe.
        _require_status(order, allowed_from)
        require_transition(order, new_status)
        if new_status in (OrderStatus.PAID, OrderStatus.EXPIRED):
            raise BusinessRuleError(
                "A card order becomes paid or expired by itself, as Stripe reports it.",
                code="card_status_managed_by_stripe",
            )
        if new_status == OrderStatus.CANCELLED:
            release_payment(db, gateway, order, may_refund=allowed_from is None)

    order = lock_order(db, order_id)
    if order is None:
        raise OrderNotFoundError("Order not found")
    _require_status(order, allowed_from)
    if new_status == OrderStatus.PAID:
        receipt = Payment(
            provider="cod"
            if order.payment_method == OrderPaymentMethod.COD.value
            else "manual",
            amount=order.total_amount,
            currency=order.currency,
        )
        record_paid(db, order, receipt, datetime.now(timezone.utc))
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


def cancel_customer_order(
    db: Session,
    order_id: int,
    user: User,
    queue: TaskQueue,
    background_tasks: BackgroundTasks,
    *,
    gateway: PaymentGateway,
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
        background_tasks,
        gateway=gateway,
        allowed_from=allowed_from,
    )


def _require_status(order: Order, allowed_from: set[OrderStatus] | None) -> None:
    if allowed_from is not None and OrderStatus(order.status) not in allowed_from:
        raise BusinessRuleError(
            "Order cannot be cancelled by customers in its current state",
            code="order_not_cancellable",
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
    order = lock_order(db, order_id, skip_locked=True)
    # It may have been paid, cancelled or extended since the job listed it.
    if (
        order is None
        or order.status != OrderStatus.PENDING.value
        or not payment_deadline_passed(order, now)
    ):
        return False

    apply_order_transition(order, OrderStatus.EXPIRED, now)
    return True


def expire_pending_orders(db: Session, gateway: PaymentGateway, on_paid: OnPaid) -> int:
    """Release the stock of orders nobody paid for in time. Returns how many expired."""
    now = datetime.now(timezone.utc)
    close_overdue_pages(db, gateway, on_paid, now)
    overdue = (
        db.query(Order.id)
        .filter(
            Order.status == OrderStatus.PENDING.value,
            Order.expires_at <= now,
            # Stripe could not say yet whether these were paid.
            ~Order.payments.any(Payment.status == "pending"),
        )
        .order_by(Order.id)
        .all()
    )

    expired_count = 0
    for (order_id,) in overdue:
        # One transaction per order: an order with inconsistent data must not keep the
        # others from releasing their stock.
        try:
            expired = _expire_overdue_order(db, order_id, now)
            db.commit()  # also releases the locks of an order that was skipped
        except Exception:
            db.rollback()
            logger.exception("Could not expire order id=%s", order_id)
            continue
        expired_count += expired
    if expired_count:
        invalidate_dashboard_cache()
    return expired_count
