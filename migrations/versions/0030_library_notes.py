"""Keep private notes and preserve manually edited Read Later titles."""

from alembic import op
import sqlalchemy as sa

revision = "0030_library_notes"
down_revision = "0029_library_reading_state"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("library_items", sa.Column("notes", sa.Text(), nullable=False, server_default=""))
    op.add_column("library_items", sa.Column("title_edited", sa.Boolean(), nullable=False, server_default="false"))


def downgrade():
    op.drop_column("library_items", "title_edited")
    op.drop_column("library_items", "notes")
