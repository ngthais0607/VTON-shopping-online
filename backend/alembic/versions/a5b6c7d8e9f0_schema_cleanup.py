"""Drop duplicate indexes, tell accented colours apart and refuse impossible values.

Revision ID: a5b6c7d8e9f0
Revises: f4a5b6c7d8e9
"""

from datetime import datetime, timezone

import sqlalchemy as sa

from alembic import op

revision = "a5b6c7d8e9f0"
down_revision = "f4a5b6c7d8e9"
branch_labels = None
depends_on = None

TABLES = (
    "users",
    "categories",
    "products",
    "product_images",
    "product_variants",
    "product_reviews",
    "orders",
    "order_items",
    "payments",
    "vton_tasks",
)

# ix_<table>_<column>: each repeats the primary key or the start of another index.
DUPLICATE_INDEXES = {
    "users": ("id",),
    "categories": ("id",),
    "products": ("id", "category_id"),
    "product_images": ("id",),
    "product_variants": ("id", "product_id", "sku"),
    "product_reviews": ("id", "user_id"),
    "orders": ("id", "user_id"),
    "order_items": ("id",),
    "payments": ("id",),
}

REQUIRED = {
    "users": ("created_at", "is_deleted"),
    "categories": ("created_at", "is_deleted"),
    "products": ("created_at", "is_active", "is_deleted"),
    "product_variants": ("created_at",),
    "product_reviews": ("created_at",),
    "orders": ("created_at",),
    "payments": ("created_at",),
}

RULES = {
    "products": {
        "ck_products_price_non_negative": "price >= 0",
        "ck_products_compare_at_price_non_negative": "compare_at_price >= 0",
    },
    "product_variants": {"ck_variants_price_non_negative": "price >= 0"},
    "product_reviews": {"ck_product_reviews_rating_range": "rating BETWEEN 1 AND 5"},
    "orders": {
        "ck_orders_total_non_negative": "total_amount >= 0",
        "ck_orders_status_known": (
            "status IN ('pending', 'confirmed', 'paid', 'shipped', 'delivered', "
            "'cancelled', 'expired')"
        ),
    },
    "order_items": {
        "ck_order_items_quantity_positive": "quantity > 0",
        "ck_order_items_unit_price_non_negative": "unit_price >= 0",
        "ck_order_items_subtotal_non_negative": "subtotal >= 0",
    },
    "payments": {
        "ck_payments_amount_non_negative": "amount >= 0",
        "ck_payments_status_known": (
            "status IN ('pending', 'paid', 'expired', 'cancelled', 'late_payment', "
            "'duplicate_payment', 'amount_mismatch')"
        ),
    },
    "vton_tasks": {
        "ck_vton_tasks_status_known": (
            "status IN ('queued', 'processing', 'succeeded', 'failed')"
        ),
    },
}

ACCENT_SENSITIVE = "utf8mb4_uca1400_as_ci"


def upgrade():
    bind = op.get_bind()
    # MariaDB cannot undo a schema change, so all rows are checked before the first one.
    _refuse_impossible_rows(bind)
    if _is_mariadb(bind):
        _refuse_colour_twins(bind, ACCENT_SENSITIVE)
    _fill_missing(bind)

    for table in TABLES:
        with op.batch_alter_table(table) as batch:
            for column in DUPLICATE_INDEXES.get(table, ()):
                batch.drop_index(f"ix_{table}_{column}")
            for column in REQUIRED.get(table, ()):
                batch.alter_column(column, existing_type=_type(column), nullable=False)
            for name, rule in RULES.get(table, {}).items():
                batch.create_check_constraint(name, rule)
    op.create_index("ix_orders_created_at", "orders", ["created_at"])
    if _is_mariadb(bind):
        op.execute("ALTER TABLE products DROP INDEX IF EXISTS ix_products_name_desc_ft")
        _compare_colours_by(ACCENT_SENSITIVE)


def downgrade():
    bind = op.get_bind()
    if _is_mariadb(bind):
        table_default = bind.scalar(
            sa.text(
                "SELECT table_collation FROM information_schema.tables "
                "WHERE table_schema = DATABASE() AND table_name = 'product_variants'"
            )
        )
        _refuse_colour_twins(bind, table_default)
        _compare_colours_by(table_default)
        op.execute(
            "ALTER TABLE products ADD FULLTEXT INDEX IF NOT EXISTS "
            "ix_products_name_desc_ft (name, description)"
        )
    op.drop_index("ix_orders_created_at", table_name="orders")
    for table in TABLES:
        with op.batch_alter_table(table) as batch:
            for name in RULES.get(table, {}):
                batch.drop_constraint(name, type_="check")
            for column in REQUIRED.get(table, ()):
                batch.alter_column(column, existing_type=_type(column), nullable=True)
            for column in DUPLICATE_INDEXES.get(table, ()):
                batch.create_index(f"ix_{table}_{column}", [column])


def _is_mariadb(bind):
    return bind.dialect.name in ("mysql", "mariadb")


def _type(column):
    return sa.DateTime() if column == "created_at" else sa.Boolean()


def _refuse_impossible_rows(bind):
    broken = []
    for table, rules in RULES.items():
        for rule in rules.values():
            ids = bind.scalars(
                sa.text(
                    f"SELECT id FROM {table} WHERE NOT ({rule}) ORDER BY id LIMIT 10"
                )
            ).all()
            if ids:
                broken.append(f"{table} {', '.join(map(str, ids))} must have {rule}")
    if broken:
        raise RuntimeError(
            f"{'; '.join(broken)}. "
            "Correct these rows before retrying; no data was changed."
        )


def _refuse_colour_twins(bind, collation):
    twins = bind.scalars(
        sa.text(
            "SELECT GROUP_CONCAT(id ORDER BY id) FROM product_variants "
            f"GROUP BY product_id, size, color_name COLLATE {collation} "
            "HAVING COUNT(*) > 1 LIMIT 10"
        )
    ).all()
    if twins:
        raise RuntimeError(
            f"{collation} sees one color_name in product_variants {'; '.join(twins)}. "
            "Rename or remove one of each before retrying; no data was changed."
        )


def _fill_missing(bind):
    """Give rows from before these columns were required the harmless value.

    They return to the admin's lists, but nothing goes on sale by itself.
    """
    now = datetime.now(timezone.utc)
    for name, columns in REQUIRED.items():
        table = sa.Table(name, sa.MetaData(), autoload_with=bind)
        for column in columns:
            value = False
            if column == "created_at":
                known = table.c.get("updated_at")
                value = now if known is None else sa.func.coalesce(known, now)
            bind.execute(
                table.update().where(table.c[column].is_(None)).values({column: value})
            )


def _compare_colours_by(collation):
    for table, rest in (
        ("product_variants", "NOT NULL DEFAULT 'Default'"),
        ("product_images", "NULL"),
    ):
        op.execute(
            f"ALTER TABLE {table} "
            f"MODIFY color_name VARCHAR(50) COLLATE {collation} {rest}"
        )
