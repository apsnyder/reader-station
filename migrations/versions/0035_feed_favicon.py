"""Cache the publisher's favicon URL alongside shared feed metadata."""

from alembic import op
import sqlalchemy as sa

revision = "0035_feed_favicon"
down_revision = "0034_display_profiles"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("feed_sources", sa.Column("favicon_url", sa.String(2048), nullable=True))


def downgrade():
    op.drop_column("feed_sources", "favicon_url")
