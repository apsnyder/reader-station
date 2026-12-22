"""Store publisher article text and per-feed Reader defaults."""

import sqlalchemy as sa
from alembic import op

revision = "0010_publisher_reader"
down_revision = "0009_feed_article_images"


def upgrade():
    op.add_column("subscriptions", sa.Column("use_reader_view", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table(
        "publisher_articles",
        sa.Column("item_id", sa.Uuid(), sa.ForeignKey("feed_items.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("original_url", sa.String(2048), nullable=False),
        sa.Column("body", sa.Text()),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
    )


def downgrade():
    op.drop_table("publisher_articles")
    op.drop_column("subscriptions", "use_reader_view")
