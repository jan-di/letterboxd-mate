"""Rename Workspaces to Sets (tables, columns, indexes)

Revision ID: 0023
Revises: 0022
"""

from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None

TABLES = [
    ("workspaces", "sets"),
    ("workspace_members", "set_members"),
    ("workspace_letterboxd_users", "set_letterboxd_users"),
]
# tables whose `workspace_id` column becomes `set_id`
COLUMN_TABLES = ["set_members", "set_letterboxd_users", "actions", "messages", "channels",
                 "telegram_pairings"]  # fmt: skip
INDEXES = [
    ("ix_workspace_members_user_id", "ix_set_members_user_id"),
    ("ix_workspace_letterboxd_users_letterboxd_id", "ix_set_letterboxd_users_letterboxd_id"),
    ("ix_actions_workspace_id", "ix_actions_set_id"),
    ("ix_channels_workspace_id", "ix_channels_set_id"),
    ("ix_telegram_pairings_workspace_id", "ix_telegram_pairings_set_id"),
]


def _rename(tables, column_tables, indexes, old_col, new_col) -> None:
    for old, new in tables:
        op.rename_table(old, new)
        op.execute(f"ALTER TABLE {new} RENAME CONSTRAINT {old}_pkey TO {new}_pkey")
    for table in column_tables:
        op.alter_column(table, old_col, new_column_name=new_col)
    for old, new in indexes:
        op.execute(f"ALTER INDEX {old} RENAME TO {new}")


def upgrade() -> None:
    _rename(TABLES, COLUMN_TABLES, INDEXES, "workspace_id", "set_id")


def downgrade() -> None:
    _rename(
        [(new, old) for old, new in TABLES],
        COLUMN_TABLES,
        [(new, old) for old, new in INDEXES],
        "set_id",
        "workspace_id",
    )
