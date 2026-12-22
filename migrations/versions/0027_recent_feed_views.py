"""Keep a short, account-scoped history of opened feed articles."""

from alembic import op
import sqlalchemy as sa

revision = "0027_recent_feed_views"
down_revision = "0026_reader_account_quotas"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "recent_feed_views",
        sa.Column("account", sa.String(64), primary_key=True),
        sa.Column("item_id", sa.Uuid(), sa.ForeignKey("feed_items.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("viewed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_recent_feed_views_item_id", "recent_feed_views", ["item_id"])


def downgrade():
    op.drop_table("recent_feed_views")
