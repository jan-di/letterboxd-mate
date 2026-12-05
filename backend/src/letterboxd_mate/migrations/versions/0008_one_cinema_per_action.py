"""one cinema per action; actions have no name (the title is derived)

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

IDENTIFYING = (
    "(type <> 'cinema_program' OR cinema_id IS NOT NULL)"
    " AND (type <> 'track_list' OR list_id IS NOT NULL)"
)


def upgrade() -> None:
    op.add_column(
        "actions",
        sa.Column(
            "cinema_id",
            sa.String(length=32),
            sa.ForeignKey("kinoheld_cinemas.id", ondelete="RESTRICT"),
        ),
    )
    op.create_index("ix_actions_cinema_id", "actions", ["cinema_id"])
    # The first cinema of an action stays on it, every further cinema gets a copy of the action.
    op.execute(
        """
        UPDATE actions a SET cinema_id = first.cinema_id
        FROM (
            SELECT DISTINCT ON (action_id) action_id, cinema_id
            FROM action_cinemas ORDER BY action_id, created_at, cinema_id
        ) first
        WHERE a.id = first.action_id
        """
    )
    op.execute(
        """
        INSERT INTO actions (id, workspace_id, type, name, enabled, compare_with, cinema_id,
                             created_at)
        SELECT gen_random_uuid(), a.workspace_id, a.type, a.name, a.enabled, a.compare_with,
               ac.cinema_id, ac.created_at
        FROM action_cinemas ac JOIN actions a ON a.id = ac.action_id
        WHERE ac.cinema_id <> a.cinema_id
        """
    )
    # Actions that had no identifying setting yet cannot exist any more.
    op.execute(
        "DELETE FROM actions WHERE (type = 'cinema_program' AND cinema_id IS NULL)"
        " OR (type = 'track_list' AND list_id IS NULL)"
    )
    op.drop_table("action_cinemas")
    op.drop_column("actions", "name")
    op.create_check_constraint("ck_action_identifying", "actions", IDENTIFYING)


def downgrade() -> None:
    op.drop_constraint("ck_action_identifying", "actions", type_="check")
    op.add_column(
        "actions", sa.Column("name", sa.String(length=80), nullable=False, server_default="Action")
    )
    op.alter_column("actions", "name", server_default=None)
    op.create_table(
        "action_cinemas",
        sa.Column(
            "action_id",
            sa.UUID(),
            sa.ForeignKey("actions.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "cinema_id",
            sa.String(length=32),
            sa.ForeignKey("kinoheld_cinemas.id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_action_cinemas_cinema_id", "action_cinemas", ["cinema_id"])
    op.execute(
        "INSERT INTO action_cinemas (action_id, cinema_id) SELECT id, cinema_id FROM actions"
        " WHERE cinema_id IS NOT NULL"
    )
    op.drop_index("ix_actions_cinema_id", table_name="actions")
    op.drop_column("actions", "cinema_id")
