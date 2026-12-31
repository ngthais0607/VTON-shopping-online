from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.core.database import Base
from app.features.orders.constants import PAYMENT_STATUSES, OrderStatus


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint("total_amount >= 0", name="ck_orders_total_non_negative"),
        CheckConstraint(
            f"status IN {tuple(status.value for status in OrderStatus)}",
            name="ck_orders_status_known",
        ),
        Index("ix_orders_user_status", "user_id", "status"),
        Index("ix_orders_status_created_at", "status", "created_at"),
        Index("ix_orders_status_expires_at", "status", "expires_at"),
    )

    id = Column(Integer, primary_key=True)
    public_code = Column(
        String(36),
        unique=True,
        index=True,
        nullable=False,
        default=lambda: uuid4().hex,
    )
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    def __init__(self, **kwargs):
        if "public_code" not in kwargs or not kwargs["public_code"]:
            kwargs["public_code"] = uuid4().hex
        super().__init__(**kwargs)

    # Legacy fields kept for backward compatibility and quick summary
    product_id = Column(Integer, ForeignKey("products.id"), nullable=True)
    product_name = Column(String(255), nullable=True)
    unit_price = Column(Numeric(12, 2), nullable=True)
    quantity = Column(Integer, nullable=True)
    total_amount = Column(Numeric(12, 2), nullable=False)

    currency = Column(String(10), nullable=False, default="VND")
    status = Column(String(50), nullable=False, default="pending")
    customer_name = Column(String(255), nullable=False)
    customer_phone = Column(String(50), nullable=False)
    shipping_address = Column(String(1000), nullable=False)
    notes = Column(String(2000), nullable=True)
    payment_method = Column(String(20), nullable=False)

    expires_at = Column(DateTime, nullable=True)
    paid_at = Column(DateTime, nullable=True)

    created_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    product = relationship("Product", back_populates="orders")
    items = relationship(
        "OrderItem", back_populates="order", cascade="all, delete-orphan"
    )
    payments = relationship(
        "Payment", back_populates="order", cascade="all, delete-orphan"
    )


class OrderCheckoutRequest(Base):
    """One successful checkout per buyer and case-sensitive request key."""

    __tablename__ = "order_checkout_requests"

    user_id = Column(Integer, ForeignKey("users.id"), primary_key=True)
    key_digest = Column(String(64), primary_key=True)
    payload_digest = Column(String(64), nullable=False)
    # NULL only while claiming the key, before the order gets its ID.
    order_id = Column(Integer, ForeignKey("orders.id", ondelete="CASCADE"), unique=True)


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_order_items_quantity_positive"),
        CheckConstraint(
            "unit_price >= 0", name="ck_order_items_unit_price_non_negative"
        ),
        CheckConstraint("subtotal >= 0", name="ck_order_items_subtotal_non_negative"),
    )

    id = Column(Integer, primary_key=True)
    order_id = Column(Integer, ForeignKey("orders.id"), nullable=False, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False, index=True)
    variant_id = Column(
        Integer, ForeignKey("product_variants.id"), nullable=False, index=True
    )
    sku = Column(String(64), nullable=False)
    size = Column(String(20), nullable=False)
    color_name = Column(String(50), nullable=False)

    product_name = Column(String(255), nullable=False)
    unit_price = Column(Numeric(12, 2), nullable=False)
    quantity = Column(Integer, nullable=False)
    subtotal = Column(Numeric(12, 2), nullable=False)

    order = relationship("Order", back_populates="items")
    product = relationship("Product", back_populates="order_items")
    variant = relationship("ProductVariant", back_populates="order_items")


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (
        UniqueConstraint(
            "provider",
            "provider_transaction_id",
            name="uq_payments_provider_trans_id",
        ),
        CheckConstraint("amount >= 0", name="ck_payments_amount_non_negative"),
        CheckConstraint(
            f"status IN {PAYMENT_STATUSES}", name="ck_payments_status_known"
        ),
    )

    id = Column(Integer, primary_key=True)
    order_id = Column(Integer, ForeignKey("orders.id"), nullable=False)

    provider = Column(String(50), nullable=False, default="vietqr")
    provider_transaction_id = Column(String(255), nullable=True)

    amount = Column(Numeric(12, 2), nullable=False)
    currency = Column(String(10), nullable=False, default="VND")
    status = Column(String(50), nullable=False, default="pending")

    checkout_url = Column(String(1000), nullable=True)

    paid_at = Column(DateTime, nullable=True)

    created_at = Column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    order = relationship("Order", back_populates="payments")
