"""worker heartbeat

Revision ID: 0013
Revises: 0012
"""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "worker_heartbeat",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("current_task", sa.String(length=100), nullable=True),
        sa.CheckConstraint("id = 1", name="ck_worker_heartbeat_single"),
    )


def downgrade() -> None:
    op.drop_table("worker_heartbeat")
