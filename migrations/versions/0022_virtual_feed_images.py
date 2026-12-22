import sqlalchemy as sa
from alembic import op

revision = "0022_virtual_feed_images"
down_revision = "0021_private_feed_restores"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "feed_images",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("source_id", sa.Uuid(), sa.ForeignKey("feed_sources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
    )
    op.create_index("ix_feed_images_source_id", "feed_images", ["source_id"])


def downgrade():
    op.drop_table("feed_images")
