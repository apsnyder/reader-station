from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0001_foundation"
down_revision = None


def upgrade():
    op.create_table(
        "bookmarks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("account", sa.String(64), nullable=False),
        sa.Column("url", sa.String(2048), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("account", "url", name="uq_bookmarks_account_url"),
    )
    op.create_index("ix_bookmarks_account", "bookmarks", ["account"])
    op.create_table(
        "browser_sessions",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("account", sa.String(64)),
        sa.Column("name", sa.String(300)),
        sa.Column("data", JSONB(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_browser_sessions_expires_at", "browser_sessions", ["expires_at"])


def downgrade():
    op.drop_table("browser_sessions")
    op.drop_table("bookmarks")
