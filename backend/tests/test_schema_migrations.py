"""The migration chain on SQLite; tests/integration has the MariaDB side."""

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from alembic import command
from tests.schema_helpers import (
    alembic_config,
    assert_database_matches_models,
    describe_schema,
)

BEFORE_CLEANUP = "f4a5b6c7d8e9"
CLEANUP = "a5b6c7d8e9f0"
REFUNDS = "b6c7d8e9f0a1"


@pytest.fixture
def url(tmp_path):
    return f"sqlite:///{(tmp_path / 'schema.db').as_posix()}"


def test_migrations_build_the_schema_the_models_describe(url):
    command.upgrade(alembic_config(url), "head")
    assert_database_matches_models(url)


def test_cleanup_fills_missing_flags_and_dates(url):
    command.upgrade(alembic_config(url), BEFORE_CLEANUP)
    engine = create_engine(url)
    with engine.begin() as db:
        db.execute(
            text(
                "INSERT INTO users (username, email, password_hash, role) "
                "VALUES ('old', 'old@example.com', 'x', 'customer')"
            )
        )
        db.execute(text("INSERT INTO categories (name, slug) VALUES ('Old', 'old')"))
        db.execute(
            text(
                "INSERT INTO products (name, slug, price, currency, updated_at) "
                "VALUES ('Old', 'old', 10, 'VND', '2026-01-02 03:04:05')"
            )
        )
        db.execute(
            text(
                "INSERT INTO orders (public_code, total_amount, currency, status, "
                "customer_name, customer_phone, shipping_address, payment_method) "
                "VALUES ('old', 10, 'VND', 'paid', 'Buyer', '09', '1 Street', 'cod')"
            )
        )

    command.upgrade(alembic_config(url), CLEANUP)

    with engine.connect() as db:
        user = db.execute(text("SELECT is_deleted, created_at FROM users")).one()
        category = db.execute(
            text("SELECT is_deleted, created_at FROM categories")
        ).one()
        product = db.execute(
            text("SELECT is_deleted, is_active, created_at FROM products")
        ).one()
        order = db.execute(text("SELECT created_at FROM orders")).one()
    engine.dispose()
    assert (user.is_deleted, category.is_deleted) == (0, 0)
    assert None not in (user.created_at, category.created_at, order.created_at)
    # Back in the admin's list, but never put on sale by a migration.
    assert (product.is_deleted, product.is_active) == (0, 0)
    assert product.created_at.startswith("2026-01-02 03:04:05")


def test_cleanup_stops_at_an_impossible_row_and_changes_nothing(url):
    command.upgrade(alembic_config(url), BEFORE_CLEANUP)
    engine = create_engine(url)
    with engine.begin() as db:
        db.execute(
            text(
                "INSERT INTO products (id, name, slug, price, currency) "
                "VALUES (7, 'Wrong', 'wrong', -1, 'VND')"
            )
        )
    before = describe_schema(url)

    with pytest.raises(RuntimeError, match=r"products 7 .*price >= 0"):
        command.upgrade(alembic_config(url), CLEANUP)

    with engine.connect() as db:
        row = db.execute(text("SELECT price, is_deleted FROM products")).one()
    engine.dispose()
    assert (row.price, row.is_deleted) == (-1, None)
    assert describe_schema(url) == before


def test_cleanup_can_be_undone(url):
    command.upgrade(alembic_config(url), BEFORE_CLEANUP)
    before = describe_schema(url)

    command.upgrade(alembic_config(url), CLEANUP)
    assert describe_schema(url) != before

    command.downgrade(alembic_config(url), BEFORE_CLEANUP)
    assert describe_schema(url) == before


def test_refunds_are_stored_and_the_migration_can_be_undone(url):
    command.upgrade(alembic_config(url), CLEANUP)
    before = describe_schema(url)
    engine = create_engine(url)
    with engine.begin() as db:
        db.execute(
            text(
                "INSERT INTO orders (id, public_code, total_amount, currency, status, "
                "customer_name, customer_phone, shipping_address, payment_method, "
                "created_at) VALUES (1, 'old', 10, 'VND', 'cancelled', 'Buyer', '09', "
                "'1 Street', 'stripe', '2026-12-31 00:00:00')"
            )
        )
        db.execute(
            text(
                "INSERT INTO payments (order_id, provider, amount, currency, status, "
                "created_at) VALUES (1, 'stripe', 10, 'VND', 'paid', "
                "'2026-12-31 00:00:00')"
            )
        )
    refund = text("UPDATE payments SET status = 'refunded', checkout_url = :page")
    # Stripe promises no length for the address of its page.
    page = {"page": "https://checkout.stripe.com/c/pay/cs_test#" + "x" * 3000}
    with pytest.raises(IntegrityError), engine.begin() as db:
        db.execute(refund, page)

    command.upgrade(alembic_config(url), REFUNDS)
    with engine.begin() as db:
        db.execute(refund, page)
    with pytest.raises(IntegrityError), engine.begin() as db:
        db.execute(text("UPDATE payments SET amount = -1"))

    command.downgrade(alembic_config(url), CLEANUP)
    assert describe_schema(url) == before
    with engine.connect() as db:
        payment = db.execute(text("SELECT status, checkout_url FROM payments")).one()
    engine.dispose()
    assert tuple(payment) == ("paid", None)
