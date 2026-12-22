"""Store inline feed article images."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0009_feed_article_images"
down_revision = "0008_feed_thumbnails"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("feed_items", sa.Column("images", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")))
    # The next scheduled check needs an article body to fill in image positions.
    op.execute("UPDATE feed_sources SET etag = NULL, last_modified = NULL "
               "WHERE NOT is_virtual AND (etag IS NOT NULL OR last_modified IS NOT NULL)")


def downgrade():
    op.drop_column("feed_items", "images")
