from enum import Enum


class OrderPaymentMethod(str, Enum):
    STRIPE = "stripe"
    COD = "cod"
    # Bank transfers, before card payment. Only old orders have it.
    VIETQR = "vietqr"


class OrderStatus(str, Enum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    PAID = "paid"
    SHIPPED = "shipped"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


PAYMENT_STATUSES = (
    "pending",  # a card payment page that can still take money
    "paid",
    "expired",
    "cancelled",
    "late_payment",
    "duplicate_payment",
    "amount_mismatch",
    "refunded",
)
