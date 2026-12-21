"""Configurable observation count per project."""

import sqlalchemy as sa
from alembic import op

revision = "79a9124b015d"
down_revision = "a2340701f375"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column("retention", sa.Integer(), server_default="10000", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("projects", "retention")
