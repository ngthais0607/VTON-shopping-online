from decimal import Decimal

from app.core.errors import (
    BusinessRuleError,
)
from app.features.orders.constants import OrderPaymentMethod, OrderStatus
from app.features.orders.domain import is_order_paid
from app.features.orders.model import Order
from app.features.orders.schemas import (
    OrderItemResponse,
    OrderResponse,
    PublicTrackingItem,
    PublicTrackingResponse,
    TrackingStep,
    mask_customer_name,
    mask_customer_phone,
)


def payment_status(order: Order) -> str:
    payments = getattr(order, "payments", []) or []
    if any(payment.status == "refunded" for payment in payments):
        return "refunded"
    # A subsequent reconciliation record must not mask a successful receipt.
    if is_order_paid(order):
        return "paid"
    if order.status in (OrderStatus.CANCELLED.value, OrderStatus.EXPIRED.value):
        return order.status
    return payments[-1].status if payments else "pending"


def _payment_step(order: Order, status: str) -> str:
    if order.payment_method == OrderPaymentMethod.COD.value:
        return "Cash on delivery order confirmed for fulfillment."
    if order.payment_method == OrderPaymentMethod.VIETQR.value:
        # Only a payment event carries a transaction id; an administrator's does not.
        matched = any(
            payment.status == "paid" and payment.provider_transaction_id
            for payment in order.payments
        )
        return (
            "VietQR transfer received and matched to this order."
            if matched
            else "VietQR bank transfer verified by an administrator."
        )
    if status == "refunded":
        return "Card payment confirmed by Stripe, then refunded in full."
    if status == "paid":
        return "Card payment confirmed by Stripe."
    if order.status == OrderStatus.PENDING.value:
        return "Waiting for your card payment."
    return "The order closed before a card payment was confirmed."


def order_to_response(order: Order) -> OrderResponse:
    order_items = getattr(order, "items", []) or []
    items_res = [
        OrderItemResponse(
            id=item.id,
            order_id=item.order_id,
            product_id=item.product_id,
            product_name=item.product_name,
            unit_price=item.unit_price,
            quantity=item.quantity,
            subtotal=item.subtotal,
            variant_id=item.variant_id,
            sku=item.sku,
            size=item.size,
            color_name=item.color_name,
        )
        for item in order_items
    ]

    if order_items:
        first_item = order_items[0]
        product_id = first_item.product_id
        if len(order_items) == 1:
            product_name = first_item.product_name
        else:
            product_name = f"{first_item.product_name} and {len(order_items) - 1} more"
        unit_price = first_item.unit_price
        quantity = sum(i.quantity for i in order_items)
    else:
        product_id = order.product_id if order.product_id is not None else 0
        product_name = order.product_name or ""
        unit_price = order.unit_price if order.unit_price is not None else Decimal(0)
        quantity = order.quantity if order.quantity is not None else 0

    public_code = getattr(order, "public_code", None)
    if not public_code:
        raise BusinessRuleError(
            f"Order {order.id} is missing a required public_code",
            code="order_missing_public_code",
        )

    return OrderResponse(
        id=order.id,
        public_code=public_code,
        user_id=order.user_id,
        product_id=product_id,
        product_name=product_name,
        unit_price=unit_price,
        quantity=quantity,
        total_amount=order.total_amount,
        total=order.total_amount,
        currency=order.currency,
        status=OrderStatus(order.status),
        customer_name=order.customer_name,
        customer_phone=order.customer_phone,
        shipping_address=order.shipping_address,
        notes=order.notes,
        payment_method=OrderPaymentMethod(order.payment_method),
        payment_status=payment_status(order),
        expires_at=order.expires_at,
        paid_at=order.paid_at,
        created_at=order.created_at,
        items=items_res,
    )


def _build_public_tracking_response(order: Order) -> PublicTrackingResponse:
    money = payment_status(order)
    paid = money in ("paid", "refunded")
    is_confirmed = order.status == OrderStatus.CONFIRMED.value
    is_shipped = order.status in {
        OrderStatus.SHIPPED.value,
        OrderStatus.DELIVERED.value,
    }
    is_delivered = order.status == OrderStatus.DELIVERED.value

    timeline = [
        TrackingStep(
            step=1,
            title="Order Placed",
            description="Order submitted and awaiting payment confirmation.",
            completed=True,
            timestamp=order.created_at,
        ),
        TrackingStep(
            step=2,
            title=(
                "Payment Verified"
                if order.payment_method != OrderPaymentMethod.COD.value
                else "Order Confirmed"
            ),
            description=_payment_step(order, money),
            completed=paid or is_confirmed or is_shipped or is_delivered,
            timestamp=order.paid_at
            if paid
            else (
                order.created_at
                if (is_confirmed or is_shipped or is_delivered)
                else None
            ),
        ),
        TrackingStep(
            step=3,
            title="Processing & Packing",
            description="Item certified and packed for express dispatch.",
            completed=is_shipped or is_delivered,
            timestamp=None,
        ),
        TrackingStep(
            step=4,
            title="Delivered",
            description="Order fulfilled and delivered to recipient.",
            completed=is_delivered,
            timestamp=None,
        ),
    ]

    items = []
    order_items = getattr(order, "items", []) or []
    for item in order_items:
        items.append(
            PublicTrackingItem(
                product_name=item.product_name,
                size=item.size,
                color_name=item.color_name,
                quantity=item.quantity,
            )
        )
    if not items and getattr(order, "product_name", None):
        items.append(
            PublicTrackingItem(
                product_name=order.product_name,
                size=None,
                color_name=None,
                quantity=getattr(order, "quantity", 1) or 1,
            )
        )

    return PublicTrackingResponse(
        public_code=order.public_code,
        status=order.status,
        payment_status=money,
        payment_method=order.payment_method,
        total_amount=order.total_amount,
        currency=order.currency,
        created_at=order.created_at,
        expires_at=order.expires_at,
        paid_at=order.paid_at,
        timeline=timeline,
        items=items,
        customer_name=mask_customer_name(order.customer_name),
        customer_phone=mask_customer_phone(order.customer_phone),
    )
