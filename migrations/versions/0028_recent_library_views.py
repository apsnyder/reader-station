"""Keep the most recent Read Later opens per account."""

from alembic import op
import sqlalchemy as sa

revision = "0028_recent_library_views"
down_revision = "0027_recent_feed_views"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "recent_library_views",
        sa.Column("account", sa.String(64), primary_key=True),
        sa.Column("item_id", sa.Uuid(), sa.ForeignKey("library_items.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("viewed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_recent_library_views_item_id", "recent_library_views", ["item_id"])


def downgrade():
    op.drop_table("recent_library_views")
