"""remember the last send attempt of a channel

Revision ID: 0017
Revises: 0016
"""

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("channels", sa.Column("last_attempt_at", sa.DateTime(timezone=True)))
    op.add_column("channels", sa.Column("last_ok", sa.Boolean()))
    op.add_column("channels", sa.Column("last_error", sa.String(length=300)))


def downgrade() -> None:
    op.drop_column("channels", "last_error")
    op.drop_column("channels", "last_ok")
    op.drop_column("channels", "last_attempt_at")
