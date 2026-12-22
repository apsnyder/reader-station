from alembic import op
import sqlalchemy as sa

revision = "0020_article_body_format"
down_revision = "0019_access_token_kind"
branch_labels = None
depends_on = None


def upgrade():
    for table in ("feed_items", "library_items"):
        op.add_column(table, sa.Column("body_format", sa.String(8), nullable=False, server_default="plain"))


def downgrade():
    for table in ("library_items", "feed_items"):
        op.drop_column(table, "body_format")
