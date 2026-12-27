"""Opt-in project access and account suspension. Existing accounts stay active."""

import sqlalchemy as sa
from alembic import op

revision = "d7352a14cd90"
down_revision = "92f8c21e1b3a"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "users",
        sa.Column("suspended", sa.Boolean(), nullable=False, server_default="0"),
    )
    op.create_table(
        "project_access",
        sa.Column(
            "project_id",
            sa.Integer(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("invited", sa.BigInteger(), nullable=False),
        sa.Column("accepted", sa.BigInteger(), nullable=True),
    )
    op.create_index("ix_project_access_user_id", "project_access", ["user_id"])


def downgrade():
    op.drop_table("project_access")
    op.drop_column("users", "suspended")
