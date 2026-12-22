"""alert_rules_and_incidents

Revision ID: b13817da8eba
Revises: 64e0014225c5
Create Date: 2026-12-18 05:02:29.992194

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b13817da8eba"
down_revision: str | Sequence[str] | None = "64e0014225c5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "incidents",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("origin", sa.String(length=10), nullable=False),
        sa.Column("signal", sa.String(length=24), nullable=False),
        sa.Column("severity", sa.String(length=12), nullable=False),
        sa.Column("opened", sa.BigInteger(), nullable=False),
        sa.Column("acknowledged", sa.BigInteger(), nullable=True),
        sa.Column("ended", sa.BigInteger(), nullable=True),
        sa.Column("outcome", sa.String(length=16), nullable=True),
        sa.Column("unread", sa.Boolean(), nullable=False),
        sa.Column("hits", sa.Integer(), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("notes", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_incident_project_active", "incidents", ["project_id", "ended"], unique=False
    )
    op.add_column("projects", sa.Column("alert_rules", sa.JSON(), nullable=True))
    op.add_column("projects", sa.Column("alert_state", sa.JSON(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    # MySQL uses the project index for its foreign key. Drop both with the table.
    op.drop_table("incidents")
    op.drop_column("projects", "alert_state")
    op.drop_column("projects", "alert_rules")
