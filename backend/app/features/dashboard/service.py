"""Read-only aggregates and projections for the admin dashboard."""

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.core.cache import get_cache
from app.features.categories.model import Category
from app.features.dashboard.schemas import (
    DashboardMetrics,
    LowStockProductSummary,
    RecentOrderSummary,
)
from app.features.orders.constants import OrderStatus
from app.features.orders.model import Order, OrderItem, Payment
from app.features.products.model import Product
from app.features.products.schemas import CategorySummary
from app.features.products.variant_model import ProductVariant


def _has_payment():
    # A later duplicate or mismatch does not reverse an existing receipt.
    return or_(
        Order.status == OrderStatus.PAID.value,
        Order.paid_at.isnot(None),
        Order.payments.any(Payment.status == "paid"),
    )


def _available_stock():
    return func.coalesce(
        select(
            func.sum(
                ProductVariant.stock_quantity
                - ProductVariant.reserved_quantity
                - ProductVariant.sold_quantity
            )
        )
        .where(
            ProductVariant.product_id == Product.id,
            ProductVariant.is_active.is_(True),
        )
        .correlate(Product)
        .scalar_subquery(),
        0,
    )


def invalidate_dashboard_cache() -> None:

    get_cache().delete("dashboard:metrics")


def get_metrics(db: Session, use_cache: bool = True) -> DashboardMetrics:
    cache = get_cache() if use_cache else None
    if cache is not None:
        cached = cache.get_json("dashboard:metrics")
        if cached is not None:
            try:
                return DashboardMetrics(**cached)
            except Exception:
                pass

    available = _available_stock()
    total_products, active_products, low_stock = db.execute(
        select(
            func.count(Product.id),
            func.coalesce(func.sum(case((Product.is_active.is_(True), 1), else_=0)), 0),
            func.coalesce(
                func.sum(case(((available >= 0) & (available < 20), 1), else_=0)),
                0,
            ),
        ).where(Product.is_deleted.is_(False))
    ).one()
    pending_orders, revenue = db.execute(
        select(
            func.coalesce(
                func.sum(case((Order.status == OrderStatus.PENDING.value, 1), else_=0)),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (
                            Order.status.notin_(
                                [OrderStatus.CANCELLED.value, OrderStatus.EXPIRED.value]
                            )
                            & _has_payment(),
                            Order.total_amount,
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
        )
    ).one()
    metrics = DashboardMetrics(
        total_products=total_products,
        active_products=active_products,
        low_stock=low_stock,
        pending_orders=pending_orders,
        revenue=revenue,
    )
    if cache is not None:
        cache.set_json("dashboard:metrics", metrics.model_dump(mode="json"), ex=60)
    return metrics


def get_recent_orders(db: Session, limit: int) -> list[RecentOrderSummary]:
    cart_names = (
        select(func.group_concat(OrderItem.product_name))
        .where(OrderItem.order_id == Order.id)
        .correlate(Order)
        .scalar_subquery()
    )
    cart_quantity = (
        select(func.sum(OrderItem.quantity))
        .where(OrderItem.order_id == Order.id)
        .correlate(Order)
        .scalar_subquery()
    )
    latest_payment_status = (
        select(Payment.status)
        .where(Payment.order_id == Order.id)
        .order_by(Payment.id.desc())
        .limit(1)
        .correlate(Order)
        .scalar_subquery()
    )
    rows = db.execute(
        select(
            Order.id,
            func.coalesce(Order.product_name, cart_names, "Order").label(
                "product_name"
            ),
            func.coalesce(Order.quantity, cart_quantity, 0).label("quantity"),
            Order.total_amount,
            Order.currency,
            Order.status,
            Order.created_at,
            case(
                (Order.payments.any(Payment.status == "refunded"), "refunded"),
                (_has_payment(), "paid"),
                else_=latest_payment_status,
            ).label("payment_status"),
        )
        .order_by(Order.created_at.desc(), Order.id.desc())
        .limit(limit)
    ).all()
    summaries = []
    for row in rows:
        if row.payment_status is not None:
            payment_status = row.payment_status
        elif row.status in (OrderStatus.CANCELLED.value, OrderStatus.EXPIRED.value):
            # No payment was recorded: use the same word as the order page.
            payment_status = row.status
        else:
            payment_status = "pending"
        summaries.append(
            RecentOrderSummary(
                id=row.id,
                product_name=row.product_name,
                quantity=row.quantity,
                total=row.total_amount,
                currency=row.currency,
                status=row.status,
                payment_status=payment_status,
                created_at=row.created_at,
            )
        )
    return summaries


def get_low_stock_products(db: Session, limit: int) -> list[LowStockProductSummary]:
    available = _available_stock()
    variant_stock = func.coalesce(
        select(func.sum(ProductVariant.stock_quantity))
        .where(
            ProductVariant.product_id == Product.id,
            ProductVariant.is_active.is_(True),
        )
        .correlate(Product)
        .scalar_subquery(),
        0,
    )
    variant_reserved = func.coalesce(
        select(func.sum(ProductVariant.reserved_quantity))
        .where(
            ProductVariant.product_id == Product.id,
            ProductVariant.is_active.is_(True),
        )
        .correlate(Product)
        .scalar_subquery(),
        0,
    )
    variant_sold = func.coalesce(
        select(func.sum(ProductVariant.sold_quantity))
        .where(
            ProductVariant.product_id == Product.id,
            ProductVariant.is_active.is_(True),
        )
        .correlate(Product)
        .scalar_subquery(),
        0,
    )
    rows = db.execute(
        select(
            Product.id,
            Product.name,
            Product.is_active,
            variant_stock.label("stock_quantity"),
            variant_reserved.label("reserved_quantity"),
            variant_sold.label("sold_quantity"),
            available.label("available_stock"),
            Category.id.label("category_id"),
            Category.name.label("category_name"),
        )
        .outerjoin(Category, Product.category_id == Category.id)
        .where(
            Product.is_deleted.is_(False),
            available >= 0,
            available < 20,
        )
        .order_by(available.asc(), Product.id.asc())
        .limit(limit)
    ).all()

    return [
        LowStockProductSummary(
            id=row.id,
            name=row.name,
            is_active=row.is_active,
            stock_quantity=row.stock_quantity,
            reserved_quantity=row.reserved_quantity,
            sold_quantity=row.sold_quantity,
            available_stock=row.available_stock,
            category=(
                CategorySummary(id=row.category_id, name=row.category_name)
                if row.category_id is not None
                else None
            ),
        )
        for row in rows
    ]
