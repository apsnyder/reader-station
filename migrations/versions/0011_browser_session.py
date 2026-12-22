"""Add the browser-session opening mode."""

from alembic import op
import sqlalchemy as sa

revision = "0011_browser_session"
down_revision = "0010_publisher_reader"


def upgrade():
    op.add_column("subscriptions", sa.Column("use_browser_session", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    op.drop_column("subscriptions", "use_browser_session")
