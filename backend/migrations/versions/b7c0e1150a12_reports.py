"""Report preferences and deadline claims. No subscriptions are created on upgrade."""

import sqlalchemy as sa
from alembic import op

revision = "b7c0e1150a12"
down_revision = "ae34081bf573"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "report_schedules",
        sa.Column(
            "project_id",
            sa.Integer(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("target_bp", sa.Integer()),
        sa.Column("cadence", sa.String(8), nullable=False),
        sa.Column("boundary", sa.BigInteger()),
        sa.Column("due", sa.BigInteger()),
        sa.Column("token", sa.String(32)),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(12), nullable=False),
        sa.Column("last_sent", sa.BigInteger()),
    )
    op.create_index("ix_report_schedules_due", "report_schedules", ["due"])
    op.create_index("ix_incident_opened", "incidents", ["project_id", "opened"])


def downgrade():
    op.drop_index("ix_incident_opened", table_name="incidents")
    op.drop_table("report_schedules")
