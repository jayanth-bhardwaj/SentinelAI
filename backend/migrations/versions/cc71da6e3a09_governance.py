"""Optional team, session, quota and retention metadata. Null preserves previous behavior."""

import sqlalchemy as sa
from alembic import op

revision = "cc71da6e3a09"
down_revision = "b7c0e1150a12"
branch_labels = None
depends_on = None

fields = {
    "users": {
        "organization": sa.JSON(),
        "project_limit": sa.Integer(),
        "ingest_limit": sa.Integer(),
    },
    "user_sessions": {
        "device_id": sa.String(32),
        "device": sa.String(64),
        "started": sa.BigInteger(),
    },
    "project_access": {"team": sa.String(32)},
    "projects": {
        "retention_days": sa.Integer(),
        "purge_at": sa.BigInteger(),
        "bucket": sa.BigInteger(),
        "used": sa.Integer(),
    },
}
indexes = [
    ("ix_audit_account_time", "audit_logs", ["user_id", "at"]),
    ("ix_session_user_expiry", "user_sessions", ["user_id", "expires"]),
    ("ix_projects_purge_at", "projects", ["purge_at"]),
]


def upgrade():
    for table, columns in fields.items():
        for name, kind in columns.items():
            op.add_column(table, sa.Column(name, kind, nullable=True))
    for name, table, keys in indexes:
        op.create_index(name, table, keys)


def downgrade():
    for name, table, _ in indexes:
        op.drop_index(name, table_name=table)
    for table, columns in fields.items():
        for name in columns:
            op.drop_column(table, name)
