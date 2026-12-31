"""Bind new try-on requests to their approved processor and retention deadline.

Revision ID: e3f4a5b6c7d8
Revises: d2e3f4a5b6c7
"""

import sqlalchemy as sa

from alembic import op

revision = "e3f4a5b6c7d8"
down_revision = "d2e3f4a5b6c7"
branch_labels = None
depends_on = None


def upgrade():
    # Old rows have no record of an approved destination. Never backfill consent.
    op.add_column(
        "vton_tasks", sa.Column("processor_key", sa.String(64), nullable=True)
    )
    op.add_column("vton_tasks", sa.Column("expires_at", sa.DateTime(), nullable=True))


def downgrade():
    op.drop_column("vton_tasks", "expires_at")
    op.drop_column("vton_tasks", "processor_key")
