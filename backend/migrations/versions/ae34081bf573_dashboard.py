"""Index dashboard windows and isolate collector state from owner configuration."""

import sqlalchemy as sa
from alembic import op

revision = "ae34081bf573"
down_revision = "f2c41e7ac8db"
branch_labels = None
depends_on = None


def upgrade():
    for field in ("collector", "response_policy"):
        op.add_column("projects", sa.Column(field, sa.JSON(), nullable=True))
    op.create_index("ix_project_received", "observations", ["project_id", "received"])


def downgrade():
    op.drop_index("ix_project_received", table_name="observations")
    op.drop_column("projects", "response_policy")
    op.drop_column("projects", "collector")
