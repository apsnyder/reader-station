"""Keep image URLs advertised by feed entries."""

import sqlalchemy as sa
from alembic import op

revision = "0008_feed_thumbnails"
down_revision = "0007_scoped_mcp"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("feed_items", sa.Column("thumbnail_url", sa.String(2048), nullable=True))


def downgrade():
    op.drop_column("feed_items", "thumbnail_url")
