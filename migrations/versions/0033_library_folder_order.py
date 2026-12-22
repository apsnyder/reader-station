"""Remember the custom order of saved items within each folder."""

from alembic import op
import sqlalchemy as sa

revision = "0033_library_folder_order"
down_revision = "0032_bookmark_folder_order"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("library_items", sa.Column("folder_position", sa.Integer(), nullable=True))


def downgrade():
    op.drop_column("library_items", "folder_position")
