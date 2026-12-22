from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0017_reader_content"
down_revision = "0016_library_organization"
branch_labels = None
depends_on = None


def upgrade():
    for table in ("publisher_articles", "library_items"):
        op.add_column(table, sa.Column("content", JSONB()))


def downgrade():
    for table in ("library_items", "publisher_articles"):
        op.drop_column(table, "content")
