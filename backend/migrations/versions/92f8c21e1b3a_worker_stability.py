"""Expiring model training claims and indexed session cleanup."""

import sqlalchemy as sa
from alembic import op

revision = "92f8c21e1b3a"
down_revision = "612bbc742bf2"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("projects", sa.Column("training_claim", sa.String(32), nullable=True))
    op.create_index("ix_user_sessions_expires", "user_sessions", ["expires"])


def downgrade():
    op.drop_index("ix_user_sessions_expires", table_name="user_sessions")
    op.drop_column("projects", "training_claim")
