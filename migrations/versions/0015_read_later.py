import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0015_read_later"
down_revision = "0014_folder_placements"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "library_items",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("account", sa.String(64), nullable=False),
        sa.Column("identity", sa.String(64), nullable=False),
        sa.Column("feed_item_id", sa.Uuid(), sa.ForeignKey("feed_items.id", ondelete="SET NULL")),
        sa.Column("original_url", sa.String(2048)),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("author", sa.String(300)),
        sa.Column("source_title", sa.String(300)),
        sa.Column("excerpt", sa.Text()),
        sa.Column("body", sa.Text()),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("account", "identity", name="uq_library_identity"),
    )
    op.create_index("ix_library_recent", "library_items", ["account", "created_at", "id"])
    op.create_table(
        "document_objects",
        sa.Column("item_id", sa.Uuid(), sa.ForeignKey("library_items.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("kind", sa.String(4), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
    )
    op.create_table(
        "library_positions",
        sa.Column("item_id", sa.Uuid(), sa.ForeignKey("library_items.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("location", JSONB(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
    )
    op.create_table(
        "document_bookmarks",
        sa.Column("item_id", sa.Uuid(), sa.ForeignKey("document_objects.item_id", ondelete="CASCADE"), primary_key=True),
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("location", JSONB(), nullable=False),
        sa.Column("label", sa.String(160), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade():
    for table in ("document_bookmarks", "library_positions", "document_objects", "library_items"):
        op.drop_table(table)
