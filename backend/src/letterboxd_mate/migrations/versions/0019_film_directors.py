"""cache the directors of films

Revision ID: 0019
Revises: 0018
"""

import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # NULL for the films cached so far: they are fetched again when a message needs them.
    op.add_column("letterboxd_films", sa.Column("directors", sa.ARRAY(sa.String(length=200))))


def downgrade() -> None:
    op.drop_column("letterboxd_films", "directors")
