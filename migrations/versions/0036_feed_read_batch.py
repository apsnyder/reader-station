"""Identify the read statuses created by a single Mark All as Read action."""

from alembic import op
import sqlalchemy as sa

revision = "0036_feed_read_batch"
down_revision = "0035_feed_favicon"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("feed_reads", sa.Column("read_batch_id", sa.Uuid(), nullable=True))


def downgrade():
    op.drop_column("feed_reads", "read_batch_id")
