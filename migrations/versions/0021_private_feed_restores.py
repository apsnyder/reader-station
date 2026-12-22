import sqlalchemy as sa
from alembic import op

revision = "0021_private_feed_restores"
down_revision = "0020_article_body_format"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("feed_items", sa.Column("restore_account", sa.String(64), nullable=False, server_default=""))
    op.drop_constraint("feed_items_source_id_external_id_key", "feed_items", type_="unique")
    op.create_unique_constraint("uq_feed_item_origin", "feed_items", ["source_id", "external_id", "restore_account"])


def downgrade():
    op.execute("DELETE FROM feed_items WHERE restore_account <> ''")
    op.drop_constraint("uq_feed_item_origin", "feed_items", type_="unique")
    op.create_unique_constraint("feed_items_source_id_external_id_key", "feed_items", ["source_id", "external_id"])
    op.drop_column("feed_items", "restore_account")
