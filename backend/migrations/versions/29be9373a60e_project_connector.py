"""project_connector

Revision ID: 29be9373a60e
Revises: b13817da8eba
Create Date: 2026-12-18 05:25:37.656722

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "29be9373a60e"
down_revision: str | Sequence[str] | None = "b13817da8eba"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("projects", sa.Column("connector", sa.JSON(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("projects", "connector")
