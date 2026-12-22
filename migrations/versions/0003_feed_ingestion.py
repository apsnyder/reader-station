from alembic import op
import sqlalchemy as sa

revision = "0003_feed_ingestion"
down_revision = "0002_job_schema"


def upgrade():
    op.create_table(
        "feed_sources",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("requested_url", sa.String(2048), nullable=False, unique=True),
        sa.Column("poll_url", sa.String(2048)),
        sa.Column("feed_url", sa.String(2048)),
        sa.Column("title", sa.String(300)),
        sa.Column("kind", sa.String(8)),
        sa.Column("etag", sa.String(1024)),
        sa.Column("last_modified", sa.String(128)),
        sa.Column("error", sa.String(300)),
        sa.Column("failures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_poll_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True)),
        sa.Column("last_success_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_feed_sources_next_poll_at", "feed_sources", ["next_poll_at"])
    op.create_table(
        "subscriptions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("account", sa.String(64), nullable=False),
        sa.Column("source_id", sa.Uuid(), sa.ForeignKey("feed_sources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("account", "source_id"),
    )
    op.create_index("ix_subscriptions_source_id", "subscriptions", ["source_id"])
    op.create_table(
        "feed_items",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("source_id", sa.Uuid(), sa.ForeignKey("feed_sources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("external_id", sa.String(64), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("author", sa.String(300), nullable=False),
        sa.Column("original_url", sa.String(2048)),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("sort_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("source_id", "external_id"),
    )
    op.create_index("ix_feed_items_order", "feed_items", ["source_id", "sort_at", "id"])
    op.create_index("ix_feed_items_received", "feed_items", ["source_id", "received_at"])
    op.create_table(
        "feed_reads",
        sa.Column("account", sa.String(64), primary_key=True),
        sa.Column("item_id", sa.Uuid(), sa.ForeignKey("feed_items.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade():
    op.drop_table("feed_reads")
    op.drop_table("feed_items")
    op.drop_table("subscriptions")
    op.drop_table("feed_sources")
