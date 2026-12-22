from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0007_scoped_mcp"
down_revision = "0006_reader_progress"


def upgrade():
    op.add_column("feed_sources", sa.Column("is_virtual", sa.Boolean(), nullable=False, server_default="false"))
    op.add_column("feed_items", sa.Column("source_references", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")))
    op.add_column("feed_items", sa.Column("idempotency_key", sa.String(128)))
    op.add_column("feed_items", sa.Column("published_by", sa.Uuid()))
    op.create_table(
        "agent_credentials",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("account", sa.String(64), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("scopes", JSONB(), nullable=False),
        sa.Column("feed_id", sa.Uuid(), sa.ForeignKey("subscriptions.id", ondelete="CASCADE")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_agent_credentials_account", "agent_credentials", ["account"])
    op.create_table(
        "agent_writes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("account", sa.String(64), nullable=False),
        sa.Column("credential_id", sa.Uuid(), nullable=False),
        sa.Column("actor", sa.String(80), nullable=False),
        sa.Column("action", sa.String(50), nullable=False),
        sa.Column("target_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_agent_writes_account", "agent_writes", ["account"])


def downgrade():
    op.drop_table("agent_writes")
    op.drop_table("agent_credentials")
    op.drop_column("feed_items", "published_by")
    op.drop_column("feed_items", "idempotency_key")
    op.drop_column("feed_items", "source_references")
    op.drop_column("feed_sources", "is_virtual")
