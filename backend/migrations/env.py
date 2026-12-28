from contextlib import nullcontext

from alembic import context

from backend.database import Base, engine

# The release runner holds a MySQL advisory lock on its own connection.
provided = context.config.attributes.get("connection")
with nullcontext(provided) if provided is not None else engine.connect() as conn:
    context.configure(connection=conn, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
