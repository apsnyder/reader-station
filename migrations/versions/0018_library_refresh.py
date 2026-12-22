from alembic import op
import sqlalchemy as sa

revision = "0018_library_refresh"
down_revision = "0017_reader_content"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("library_items", sa.Column("refresh_status", sa.String(12), nullable=True))


def downgrade():
    op.drop_column("library_items", "refresh_status")
