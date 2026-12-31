from enum import Enum


class OrderPaymentMethod(str, Enum):
    VIETQR = "vietqr"
    COD = "cod"


class OrderStatus(str, Enum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    PAID = "paid"
    SHIPPED = "shipped"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


# "pending" is no longer written, but orders may still hold such a receipt and close it.
PAYMENT_STATUSES = (
    "pending",
    "paid",
    "expired",
    "cancelled",
    "late_payment",
    "duplicate_payment",
    "amount_mismatch",
)
