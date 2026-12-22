from alembic import op
from procrastinate.schema import SchemaManager

revision = "0002_job_schema"
down_revision = "0001_foundation"


def upgrade():
    # Run the bundled initial schema in the Alembic transaction so retries are safe.
    connection = op.get_bind().connection.driver_connection
    connection.execute(SchemaManager.get_schema(), prepare=False)


def downgrade():
    raise RuntimeError("Removing the worker schema would destroy jobs. Restore a database backup to roll back.")
