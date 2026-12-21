"""Persistent per-stream models and coalesced training schedule."""

import sqlalchemy as sa
from alembic import op

revision = "612bbc742bf2"
down_revision = "79a9124b015d"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("projects", sa.Column("training_due", sa.BigInteger(), nullable=True))
    op.add_column(
        "projects",
        sa.Column("auto_train", sa.Boolean(), server_default=sa.true(), nullable=False),
    )
    op.create_index("ix_projects_training_due", "projects", ["training_due"])
    op.create_table(
        "model_versions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "project_id",
            sa.Integer(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("origin", sa.String(10), nullable=False),
        sa.Column("metric", sa.String(24), nullable=False),
        sa.Column("trained", sa.BigInteger(), nullable=False),
        sa.Column("last_id", sa.Integer(), nullable=False),
        sa.Column("report", sa.JSON(), nullable=False),
        sa.Column("artifact", sa.JSON(), nullable=False),
    )
    op.create_index("ix_project_version", "model_versions", ["project_id", "id"])


def downgrade():
    op.drop_table("model_versions")
    op.drop_index("ix_projects_training_due", table_name="projects")
    op.drop_column("projects", "training_due")
    op.drop_column("projects", "auto_train")
