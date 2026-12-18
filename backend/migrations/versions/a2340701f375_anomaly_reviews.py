"""anomaly_reviews

Revision ID: a2340701f375
Revises: 29be9373a60e
Create Date: 2026-12-18 05:52:28.855770

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a2340701f375"
down_revision: str | Sequence[str] | None = "29be9373a60e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("observations", sa.Column("reviews", sa.JSON(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("observations", "reviews")
