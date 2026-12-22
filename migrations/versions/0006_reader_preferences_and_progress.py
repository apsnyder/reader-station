from alembic import op
import sqlalchemy as sa

revision = "0006_reader_progress"
down_revision = "0005_subscription_title"


def upgrade():
    op.add_column("subscriptions", sa.Column("open_original", sa.Boolean(), nullable=False, server_default="false"))
    op.create_table(
        "reader_settings",
        sa.Column("account", sa.String(64), primary_key=True),
        sa.Column("theme", sa.String(8)),
        sa.Column("font_size", sa.Integer(), nullable=False, server_default="18"),
        sa.CheckConstraint("theme IN ('light', 'dark', 'sepia')"),
        sa.CheckConstraint("font_size BETWEEN 14 AND 32"),
    )
    op.create_table(
        "reading_progress",
        sa.Column("account", sa.String(64), primary_key=True),
        sa.Column("item_id", sa.Uuid(), sa.ForeignKey("feed_items.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("anchor", sa.String(32)),
        sa.Column("character_offset", sa.Integer(), nullable=False),
        sa.Column("fraction", sa.Float(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("fraction BETWEEN 0 AND 1"),
        sa.CheckConstraint("character_offset BETWEEN 0 AND 200000"),
        sa.CheckConstraint("revision >= 1"),
    )


def downgrade():
    op.drop_table("reading_progress")
    op.drop_table("reader_settings")
    op.drop_column("subscriptions", "open_original")
