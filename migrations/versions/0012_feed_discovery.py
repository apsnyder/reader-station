"""Store short-lived feed discovery results."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0012_feed_discovery"
down_revision = "0011_browser_session"


def upgrade():
    op.create_table(
        "feed_discoveries",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("account", sa.String(64), nullable=False),
        sa.Column("url", sa.String(2048), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("feeds", JSONB()),
        sa.Column("error", sa.String(200)),
        sa.UniqueConstraint("account", "url"),
    )
    op.create_index("ix_feed_discovery_age", "feed_discoveries", ["requested_at"])


def downgrade():
    op.drop_table("feed_discoveries")
