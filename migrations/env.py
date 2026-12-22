from alembic import context

from reader_station.db import Base, engine
from reader_station import agent_models, feed_models, library_models, organization_models, reader_models  # noqa: F401


def include_name(name, type_, _parent_names):
    return type_ != "table" or not name.startswith("procrastinate_")


with engine().connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata, include_name=include_name)
    with context.begin_transaction():
        context.run_migrations()
