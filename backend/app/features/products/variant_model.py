from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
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
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import relationship

from app.core.database import Base

# MariaDB ignores accents by default, but "Đỏ" and "Đô" are two colours.
COLOR_NAME = String(50).with_variant(
    mysql.VARCHAR(50, collation="utf8mb4_uca1400_as_ci"), "mysql", "mariadb"
)


class ProductVariant(Base):
    __tablename__ = "product_variants"
    __table_args__ = (
        UniqueConstraint(
            "product_id", "size", "color_name", name="uq_variants_product_size_color"
        ),
        UniqueConstraint("sku", name="uq_product_variants_sku"),
        CheckConstraint("price >= 0", name="ck_variants_price_non_negative"),
        CheckConstraint("stock_quantity >= 0", name="ck_variants_stock_non_negative"),
        CheckConstraint(
            "reserved_quantity >= 0", name="ck_variants_reserved_non_negative"
        ),
        CheckConstraint("sold_quantity >= 0", name="ck_variants_sold_non_negative"),
        CheckConstraint(
            "reserved_quantity + sold_quantity <= stock_quantity",
            name="ck_variants_reserved_sold_lte_stock",
        ),
        CheckConstraint(
            "reserved_quantity >= 0 AND sold_quantity >= 0 "
            "AND reserved_quantity + sold_quantity <= stock_quantity",
            name="ck_variants_inventory_bounds",
        ),
        Index("ix_product_variants_product_active", "product_id", "is_active"),
    )

    id = Column(Integer, primary_key=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False)
    sku = Column(String(64), nullable=False)
    size = Column(String(20), nullable=False, default="ONE_SIZE")
    color_name = Column(COLOR_NAME, nullable=False, default="Default")
    color_hex = Column(String(7), nullable=True)
    price = Column(Numeric(12, 2), nullable=True)

    stock_quantity = Column(Integer, nullable=False, default=0)
    reserved_quantity = Column(Integer, nullable=False, default=0)
    sold_quantity = Column(Integer, nullable=False, default=0)

    @property
    def available_stock(self) -> int:
        return max(
            0,
            (self.stock_quantity or 0)
            - (self.reserved_quantity or 0)
            - (self.sold_quantity or 0),
        )

    @property
    def in_stock(self) -> bool:
        return self.available_stock > 0

    is_active = Column(Boolean, nullable=False, default=True, index=True)

    created_at = Column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    product = relationship("Product", back_populates="variants")
    order_items = relationship("OrderItem", back_populates="variant")
    adjustments = relationship(
        "InventoryAdjustment",
        back_populates="variant",
        cascade="all, delete-orphan",
        order_by="desc(InventoryAdjustment.created_at)",
    )


class InventoryAdjustment(Base):
    __tablename__ = "inventory_adjustments"

    id = Column(Integer, primary_key=True)
    variant_id = Column(
        Integer,
        ForeignKey("product_variants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    old_stock = Column(Integer, nullable=False)
    new_stock = Column(Integer, nullable=False)
    delta = Column(Integer, nullable=False)
    reason = Column(String(500), nullable=False)
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )

    variant = relationship("ProductVariant", back_populates="adjustments")
    user = relationship("User")
