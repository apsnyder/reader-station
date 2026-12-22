"""Remember the custom order of bookmarks within each folder."""

from alembic import op
import sqlalchemy as sa

revision = "0032_bookmark_folder_order"
down_revision = "0031_bookmark_notes"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("bookmarks", sa.Column("folder_position", sa.Integer(), nullable=True))


def downgrade():
    op.drop_column("bookmarks", "folder_position")
