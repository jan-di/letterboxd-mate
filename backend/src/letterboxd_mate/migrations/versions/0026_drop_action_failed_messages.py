"""remove the action_failed messages, which are no longer sent

Revision ID: 0026
Revises: 0025
"""

from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DELETE FROM messages WHERE type = 'action_failed'")


def downgrade() -> None:
    pass
