"""Let a card payment be refunded, and keep the whole address of its page.

Revision ID: b6c7d8e9f0a1
Revises: a5b6c7d8e9f0
"""

import sqlalchemy as sa

from alembic import op

revision = "b6c7d8e9f0a1"
down_revision = "a5b6c7d8e9f0"
branch_labels = None
depends_on = None

RULE = "ck_payments_status_known"
BEFORE = (
    "status IN ('pending', 'paid', 'expired', 'cancelled', 'late_payment', "
    "'duplicate_payment', 'amount_mismatch')"
)
AFTER = (
    "status IN ('pending', 'paid', 'expired', 'cancelled', 'late_payment', "
    "'duplicate_payment', 'amount_mismatch', 'refunded')"
)


def upgrade():
    with op.batch_alter_table("payments") as batch:
        batch.drop_constraint(RULE, type_="check")
        batch.create_check_constraint(RULE, AFTER)
        batch.alter_column(
            "checkout_url", existing_type=sa.String(1000), type_=sa.Text()
        )


def downgrade():
    # The version before knows neither this state nor an address this long.
    op.execute("UPDATE payments SET status = 'paid' WHERE status = 'refunded'")
    op.execute(
        "UPDATE payments SET checkout_url = NULL WHERE LENGTH(checkout_url) > 1000"
    )
    with op.batch_alter_table("payments") as batch:
        batch.drop_constraint(RULE, type_="check")
        batch.create_check_constraint(RULE, BEFORE)
        batch.alter_column(
            "checkout_url", existing_type=sa.Text(), type_=sa.String(1000)
        )
