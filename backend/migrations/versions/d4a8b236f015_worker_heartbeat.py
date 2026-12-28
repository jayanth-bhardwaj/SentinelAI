"""Worker availability when the task queues are empty."""

import sqlalchemy as sa
from alembic import op

revision = "d4a8b236f015"
down_revision = "cc71da6e3a09"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "worker_heartbeat",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("build", sa.String(96), nullable=False),
        sa.Column("last_seen", sa.BigInteger(), nullable=False),
    )


def downgrade():
    op.drop_table("worker_heartbeat")
