"""Store personal notes on bookmarks."""

from alembic import op
import sqlalchemy as sa

revision = "0031_bookmark_notes"
down_revision = "0030_library_notes"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("bookmarks", sa.Column("notes", sa.Text(), nullable=False, server_default=""))


def downgrade():
    op.drop_column("bookmarks", "notes")
