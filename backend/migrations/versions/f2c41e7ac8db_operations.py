"""Group independent resources under a project and add operations metadata."""

import sqlalchemy as sa
from alembic import op

revision = "f2c41e7ac8db"
down_revision = "d7352a14cd90"
branch_labels = None
depends_on = None

fields = [
    ("projects", "ops", sa.JSON(), False),
    ("projects", "heartbeat_due", sa.BigInteger(), True),
    ("observations", "trace_id", sa.String(64), True),
    ("incidents", "triage", sa.JSON(), False),
    ("incidents", "escalate_at", sa.BigInteger(), True),
]


def upgrade():
    with op.batch_alter_table("projects") as batch:
        batch.add_column(sa.Column("parent_id", sa.Integer(), nullable=True))
        batch.create_index("ix_projects_parent_id", ["parent_id"])
        batch.create_foreign_key("fk_service_root", "projects", ["parent_id"], ["id"])
    for table, key, ty, index in fields:
        op.add_column(table, sa.Column(key, ty, nullable=True))
        if index:
            op.create_index(f"ix_{table}_{key}", table, [key])
    op.create_table(
        "notification_queue",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "project_id",
            sa.Integer(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("incident_id", sa.Integer(), nullable=False),
        sa.Column("channel", sa.String(12), nullable=False),
        sa.Column("event", sa.String(16), nullable=False),
        sa.Column("created", sa.BigInteger(), nullable=False),
        sa.Column("due", sa.BigInteger(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sqlite_autoincrement=True,
    )
    for key in ("project_id", "due"):
        op.create_index("ix_notification_queue_" + key, "notification_queue", [key])


def downgrade():
    # Removing a parent relationship changes inherited access. Never silently flatten live projects.
    if (
        op.get_bind()
        .execute(sa.text("SELECT 1 FROM projects WHERE parent_id IS NOT NULL LIMIT 1"))
        .first()
    ):
        raise RuntimeError("Migrate linked services before downgrading.")
    op.drop_table("notification_queue")
    for table, key, _, index in reversed(fields):
        if index:
            op.drop_index(f"ix_{table}_{key}", table_name=table)
        op.drop_column(table, key)
    with op.batch_alter_table("projects") as batch:
        batch.drop_constraint("fk_service_root", type_="foreignkey")
        batch.drop_index("ix_projects_parent_id")
        batch.drop_column("parent_id")
