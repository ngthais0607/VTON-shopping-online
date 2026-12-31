import hmac
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import (
    AuthenticationError,
    BusinessRuleError,
    ResourceNotFoundError,
)
from app.core.schemas import Page
from app.features.dashboard.service import invalidate_dashboard_cache
from app.features.orders.constants import OrderPaymentMethod, OrderStatus
from app.features.orders.domain import (
    apply_order_transition,
    is_order_paid,
    payment_deadline_passed,
)
from app.features.orders.model import Order, Payment
from app.features.orders.schemas import (
    LatePaymentResponse,
    VietQRWebhookPayload,
    VietQRWebhookResponse,
)
from app.features.orders.transitions import (
    _record_paid,
    _resolve_and_lock_order_inventory,
)
from app.features.orders.vietqr_memo import parse_order_ids_from_memo
from app.integrations.vietqr import to_vnd_amount

logger = logging.getLogger(__name__)


def _is_payment_transaction_uniqueness_error(exc: IntegrityError) -> bool:
    msg = str(exc).lower()
    return (
        "uq_payments_provider_trans_id" in msg
        or "payments.provider" in msg
        or ("duplicate entry" in msg and "provider" in msg)
        or ("unique constraint failed" in msg and "provider" in msg)
    )


def _bank_time(
    transacted_at: datetime | None, order: Order, now: datetime, settings: Settings
) -> datetime:
    """When the bank says the transfer happened, in UTC, or the receipt time.

    Vietnamese gateways usually send local wall-clock time without an offset,
    so a naive value is read in the configured provider offset, not as UTC.
    """
    if transacted_at is None:
        return now
    if transacted_at.tzinfo is None:
        provider_tz = timezone(
            timedelta(minutes=settings.vietqr_webhook_utc_offset_minutes)
        )
        transacted_at = transacted_at.replace(tzinfo=provider_tz)
    transacted_at = transacted_at.astimezone(timezone.utc)
    created_at = order.created_at
    if created_at is not None and created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    # A time before the order existed or after receipt cannot be right (wrong
    # offset or clock). Fall back to the receipt time rather than trust it.
    if transacted_at > now or (created_at is not None and transacted_at < created_at):
        logger.warning(
            "VietQR transacted_at outside the order lifetime order=%s; using receipt time",
            order.id,
        )
        return now
    return transacted_at


def process_vietqr_webhook(
    db: Session,
    payload: VietQRWebhookPayload,
    secret_header: str | None,
) -> VietQRWebhookResponse:
    settings = get_settings()
    configured_secret = settings.vietqr_webhook_secret
    if (
        not configured_secret
        or not secret_header
        or not hmac.compare_digest(secret_header, configured_secret)
    ):
        raise AuthenticationError(
            "Invalid or missing webhook secret", code="unauthorized_webhook"
        )

    # In production the recipient account must be stated and match: without it a valid
    # secret could confirm a transfer made to some other account.
    account_missing = (
        payload.account_number is None and settings.app_env == "production"
    )
    if account_missing or (
        payload.account_number is not None
        and payload.account_number != settings.vietqr_account_no
    ):
        raise BusinessRuleError(
            "Webhook recipient account does not match the configured account",
            code="account_mismatch",
        )

    distinct_order_ids = parse_order_ids_from_memo(payload.content)
    if not distinct_order_ids:
        logger.warning(
            "VietQR webhook memo does not match pattern: %s", payload.content
        )
        raise BusinessRuleError("Invalid memo content", code="invalid_webhook_memo")

    if len(distinct_order_ids) > 1:
        raise BusinessRuleError(
            "Multi-order payments are not supported in this version",
            code="unsupported_multi_order_payment",
        )
    order_ids = distinct_order_ids

    existing_payment = (
        db.query(Payment)
        .filter(
            Payment.provider == "vietqr",
            Payment.provider_transaction_id == payload.transaction_id,
        )
        .first()
    )
    if existing_payment:
        if existing_payment.order_id not in order_ids:
            raise BusinessRuleError(
                f"Transaction {payload.transaction_id} is already associated with order {existing_payment.order_id}",
                code="transaction_order_mismatch",
            )
        logger.info(
            "VietQR webhook transaction %s already processed for order %s",
            payload.transaction_id,
            existing_payment.order_id,
        )
        return VietQRWebhookResponse(
            status="already_processed",
            message="Transaction already processed",
            order_ids=[existing_payment.order_id],
        )

    # 1. Lock variants in ascending order first to avoid deadlocks
    locked_variants = _resolve_and_lock_order_inventory(db, order_ids)

    # 2. Lock orders in ascending order with populate_existing and FOR UPDATE
    orders = (
        db.query(Order)
        .filter(Order.id.in_(order_ids))
        .order_by(Order.id.asc())
        .populate_existing()
        .with_for_update()
        .all()
    )
    if len(orders) != len(order_ids):
        raise ResourceNotFoundError(
            "One or more orders in memo not found", code="orders_not_found"
        )

    # Check under lock whether this transaction was already processed
    existing_payment = (
        db.query(Payment)
        .filter(
            Payment.provider == "vietqr",
            Payment.provider_transaction_id == payload.transaction_id,
        )
        .first()
    )
    if existing_payment:
        if existing_payment.order_id not in order_ids:
            raise BusinessRuleError(
                f"Transaction {payload.transaction_id} is already associated with order {existing_payment.order_id}",
                code="transaction_order_mismatch",
            )
        logger.info(
            "VietQR webhook transaction %s already processed for order %s",
            payload.transaction_id,
            existing_payment.order_id,
        )
        return VietQRWebhookResponse(
            status="already_processed",
            message="Transaction already processed",
            order_ids=[existing_payment.order_id],
        )

    # Memos referencing multiple orders were rejected above.
    order = orders[0]
    if (
        order.payment_method != OrderPaymentMethod.VIETQR.value
        or order.currency != "VND"
    ):
        raise BusinessRuleError(
            "This order does not accept VietQR payments",
            code="invalid_payment_order_status",
        )

    # A timely bank transfer may arrive after the deadline. Only a pending
    # reservation may be settled; never resurrect stock released by the worker.
    now = datetime.now(timezone.utc)
    paid_at = _bank_time(payload.transacted_at, order, now, settings)
    if order.status == OrderStatus.PENDING.value:
        for item in order.items:
            item.variant = locked_variants.get(item.variant_id)
        if payment_deadline_passed(order, paid_at):
            apply_order_transition(order, OrderStatus.EXPIRED, now)

    if to_vnd_amount(order.total_amount) != to_vnd_amount(payload.amount):
        status = "amount_mismatch"
        message = "Received amount recorded for manual reconciliation"
    elif order.status in (OrderStatus.EXPIRED.value, OrderStatus.CANCELLED.value):
        status = "late_payment"
        message = "Order is expired or cancelled; recorded as late payment"
    elif is_order_paid(order):
        status = "duplicate_payment"
        message = "Order has already been paid; recorded as duplicate payment"
    elif order.status == OrderStatus.PENDING.value:
        _record_paid(db, order, "vietqr", payload.transaction_id, paid_at)
        status = "success"
        message = "Payment processed successfully"
    else:
        raise BusinessRuleError(
            f"Cannot process payment for order {order.id} in status '{order.status}'",
            code="invalid_payment_order_status",
        )

    if status != "success":
        db.add(
            Payment(
                order_id=order.id,
                provider="vietqr",
                provider_transaction_id=payload.transaction_id,
                amount=payload.amount,
                currency=order.currency,
                status=status,
                paid_at=paid_at,
            )
        )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if not _is_payment_transaction_uniqueness_error(exc):
            raise
        recorded = (
            db.query(Payment)
            .filter_by(
                provider="vietqr", provider_transaction_id=payload.transaction_id
            )
            .first()
        )
        if recorded is None:
            raise
        if recorded.order_id not in order_ids:
            raise BusinessRuleError(
                "Transaction is already associated with another order",
                code="transaction_order_mismatch",
            ) from exc
        return VietQRWebhookResponse(
            status="already_processed",
            message="Transaction already recorded",
            order_ids=order_ids,
        )

    invalidate_dashboard_cache()
    return VietQRWebhookResponse(status=status, message=message, order_ids=order_ids)


def list_late_payments(
    db: Session,
    limit: int = 10,
    offset: int = 0,
) -> Page[LatePaymentResponse]:
    query = (
        db.query(Payment, Order)
        .join(Order, Payment.order_id == Order.id)
        .filter(
            Payment.status.in_(("late_payment", "duplicate_payment", "amount_mismatch"))
        )
        .order_by(Payment.id.desc())
    )
    total = query.count()
    results = query.offset(offset).limit(limit).all()

    items = [
        LatePaymentResponse(
            id=payment.id,
            order_id=payment.order_id,
            provider=payment.provider,
            provider_transaction_id=payment.provider_transaction_id,
            amount=float(payment.amount),
            currency=payment.currency,
            status=payment.status,
            paid_at=payment.paid_at,
            created_at=payment.created_at,
            order_status=order.status,
            customer_name=order.customer_name,
            customer_phone=order.customer_phone,
        )
        for payment, order in results
    ]
    return Page(items=items, total=total, limit=limit, offset=offset)
