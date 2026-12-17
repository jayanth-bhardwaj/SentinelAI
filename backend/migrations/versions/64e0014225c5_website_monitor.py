"""website_monitor

Revision ID: 64e0014225c5
Revises: 5e6872d9e88c
Create Date: 2026-12-17 07:13:04.437555

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "64e0014225c5"
down_revision: str | Sequence[str] | None = "5e6872d9e88c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "projects", sa.Column("website", sa.String(length=512), nullable=True)
    )
    op.add_column("projects", sa.Column("next_check", sa.BigInteger(), nullable=True))
    op.create_index(
        op.f("ix_projects_next_check"), "projects", ["next_check"], unique=False
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f("ix_projects_next_check"), table_name="projects")
    op.drop_column("projects", "next_check")
    op.drop_column("projects", "website")
