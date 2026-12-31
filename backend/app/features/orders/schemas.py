import re
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.schemas import UtcDatetime
from app.features.orders.constants import OrderPaymentMethod, OrderStatus
from app.features.orders.domain import aggregate_cart_items

MAX_VARIANT_QUANTITY = 99


class CartItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    variant_id: int = Field(gt=0)
    quantity: int = Field(default=1, ge=1, le=MAX_VARIANT_QUANTITY)
    expected_unit_price: Decimal | None = Field(
        default=None, ge=0, max_digits=12, decimal_places=2, allow_inf_nan=False
    )
    expected_currency: str | None = Field(default=None, min_length=1, max_length=10)


class CheckoutCommand(BaseModel):
    items: list[CartItemRequest] = Field(min_length=1, max_length=50)
    customer_name: str
    customer_phone: str
    shipping_address: str
    notes: str | None = Field(default=None, max_length=2000)
    payment_method: OrderPaymentMethod = OrderPaymentMethod.VIETQR

    @field_validator("items")
    @classmethod
    def validate_variant_quantities(
        cls, items: list[CartItemRequest]
    ) -> list[CartItemRequest]:
        if any(
            qty > MAX_VARIANT_QUANTITY for qty in aggregate_cart_items(items).values()
        ):
            raise ValueError(f"At most {MAX_VARIANT_QUANTITY} units per variant")
        return items

    @field_validator("customer_name")
    @classmethod
    def validate_customer_name(cls, v: str) -> str:
        trimmed = v.strip()
        if len(trimmed) < 2 or len(trimmed) > 100:
            raise ValueError("Customer name must be between 2 and 100 characters")
        return trimmed

    @field_validator("customer_phone")
    @classmethod
    def validate_customer_phone(cls, v: str) -> str:
        cleaned = re.sub(r"[\s.\-]+", "", v)
        match = re.match(r"^(0|\+84)(3|5|7|8|9)\d{8}$", cleaned)
        if not match:
            raise ValueError("Invalid Vietnamese phone number")
        if cleaned.startswith("+84"):
            cleaned = "0" + cleaned[3:]
        return cleaned

    @field_validator("shipping_address")
    @classmethod
    def validate_shipping_address(cls, v: str) -> str:
        trimmed = v.strip()
        if len(trimmed) < 10 or len(trimmed) > 1000:
            raise ValueError("Shipping address must be between 10 and 1000 characters")
        return trimmed

    @field_validator("notes")
    @classmethod
    def validate_notes(cls, v: str | None) -> str | None:
        if v is None:
            return None
        trimmed = v.strip()
        return trimmed if trimmed else None


class OrderPatchStatus(BaseModel):
    status: OrderStatus


class VietQRResponse(BaseModel):
    qr_url: str
    bank_id: str
    bank_name: str
    account_no: str
    account_name: str
    memo: str
    amount: int


class VietQRWebhookPayload(BaseModel):
    transaction_id: str = Field(min_length=1, max_length=100)
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2, allow_inf_nan=False)
    content: str = Field(min_length=1, max_length=500)
    account_number: str | None = None
    bank_code: str | None = None
    transacted_at: UtcDatetime | None = None


class VietQRWebhookResponse(BaseModel):
    status: str
    message: str
    order_ids: list[int]


class LatePaymentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    order_id: int
    provider: str
    provider_transaction_id: str | None = None
    amount: float
    currency: str
    status: str
    paid_at: UtcDatetime | None = None
    created_at: UtcDatetime | None = None
    order_status: str | None = None
    customer_name: str | None = None
    customer_phone: str | None = None


class OrderItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    order_id: int
    product_id: int
    product_name: str
    unit_price: float
    quantity: int
    subtotal: float
    variant_id: int | None = None
    sku: str | None = None
    size: str | None = None
    color_name: str | None = None


class OrderResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    public_code: str
    user_id: int | None
    product_id: int | None = None
    product_name: str | None = None
    unit_price: float | None = None
    quantity: int | None = None
    total_amount: float
    total: float
    currency: str
    status: OrderStatus
    customer_name: str
    customer_phone: str
    shipping_address: str
    notes: str | None
    payment_method: OrderPaymentMethod
    payment_status: str
    # What the bank transfer must say. Only VietQR orders have one.
    payment_memo: str | None = None
    expires_at: UtcDatetime | None
    paid_at: UtcDatetime | None
    created_at: UtcDatetime | None
    items: list[OrderItemResponse] = []


class CheckoutResponse(BaseModel):
    message: str
    orders: list[OrderResponse]
    total_amount: float
    payment_method: OrderPaymentMethod
    vietqr: VietQRResponse | None = None


class TrackingStep(BaseModel):
    step: int
    title: str
    description: str
    completed: bool
    timestamp: UtcDatetime | None


class TrackingResponse(OrderResponse):
    timeline: list[TrackingStep]
    vietqr: VietQRResponse | None = None


def mask_customer_name(name: str | None) -> str:
    if not name or not name.strip():
        return ""
    tokens = name.strip().split()
    if len(tokens) == 1:
        tok = tokens[0]
        return f"{tok[0]}***"
    first = tokens[0]
    initials = [f"{t[0]}." for t in tokens[1:] if t]
    return f"{first} {' '.join(initials)}"


def mask_customer_phone(phone: str | None) -> str:
    if not phone:
        return ""
    import re

    cleaned = re.sub(r"[\s.\-]+", "", phone)
    if cleaned.startswith("+84"):
        cleaned = "0" + cleaned[3:]
    elif cleaned.startswith("84") and len(cleaned) == 11:
        cleaned = "0" + cleaned[2:]

    if len(cleaned) >= 4:
        return f"{cleaned[:2]}******{cleaned[-2:]}"
    return f"{cleaned[:1]}******{cleaned[-1:]}" if cleaned else "******"


class PublicTrackingItem(BaseModel):
    product_name: str
    size: str | None = None
    color_name: str | None = None
    quantity: int


class PublicTrackingResponse(BaseModel):
    public_code: str
    status: OrderStatus
    payment_status: str
    payment_method: OrderPaymentMethod
    total_amount: float
    currency: str
    created_at: UtcDatetime | None = None
    expires_at: UtcDatetime | None = None
    paid_at: UtcDatetime | None = None
    timeline: list[TrackingStep] = []
    items: list[PublicTrackingItem] = []
    vietqr: VietQRResponse | None = None
    customer_name: str
    customer_phone: str
