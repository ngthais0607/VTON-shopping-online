"""Values the API already refuses must not get into the tables another way either."""

import pytest
from sqlalchemy.exc import IntegrityError

from app.features.categories.model import Category
from app.features.orders.model import Order, OrderItem, Payment
from app.features.products.model import Product, ProductReview
from app.features.products.variant_model import ProductVariant
from app.features.users.model import User
from app.features.vton.model import VtonTask, _utcnow
from tests.factories import make_product


@pytest.fixture
def rows(db_session):
    """One valid row of every table with a rule."""
    user = User(username="buyer", email="buyer@example.com", password_hash="x")
    category = Category(name="Tops")
    product = make_product(db_session)
    db_session.add_all([user, category])
    db_session.flush()
    variant = product.variants[0]
    order = Order(
        user_id=user.id,
        total_amount=100,
        customer_name="Buyer",
        customer_phone="0901234567",
        shipping_address="1 Street",
        payment_method="vietqr",
    )
    order.items = [
        OrderItem(
            product_id=product.id,
            variant_id=variant.id,
            sku=variant.sku,
            size=variant.size,
            color_name=variant.color_name,
            product_name=product.name,
            unit_price=100,
            quantity=1,
            subtotal=100,
        )
    ]
    order.payments = [Payment(provider="vietqr", amount=100)]
    review = ProductReview(product_id=product.id, user_id=user.id)
    task = VtonTask(
        id="task",
        user_id=user.id,
        product_id=product.id,
        cloth_type="upper",
        engine="fashn",
        garment_object="garment.png",
        consent_at=_utcnow(),
    )
    db_session.add_all([order, review, task])
    db_session.flush()
    found = [user, category, product, variant, order, review, task]
    found += [order.items[0], order.payments[0]]
    return {type(row): row for row in found}


@pytest.mark.parametrize(
    "model, column, value",
    [
        (Product, "price", -1),
        (Product, "compare_at_price", -1),
        (ProductVariant, "price", -1),
        (ProductReview, "rating", 0),
        (ProductReview, "rating", 6),
        (Order, "total_amount", -1),
        (Order, "status", "unknown"),
        (OrderItem, "quantity", 0),
        (OrderItem, "unit_price", -1),
        (OrderItem, "subtotal", -1),
        (Payment, "amount", -1),
        (Payment, "status", "unknown"),
        (VtonTask, "status", "unknown"),
        (Product, "is_active", None),
        (Product, "is_deleted", None),
        (Category, "is_deleted", None),
        (User, "is_deleted", None),
        (User, "created_at", None),
        (Category, "created_at", None),
        (Product, "created_at", None),
        (ProductVariant, "created_at", None),
        (ProductReview, "created_at", None),
        (Order, "created_at", None),
        (Payment, "created_at", None),
    ],
    ids=lambda part: getattr(part, "__name__", str(part)),
)
def test_database_refuses_an_impossible_value(db_session, rows, model, column, value):
    setattr(rows[model], column, value)
    with pytest.raises(IntegrityError):
        db_session.flush()
