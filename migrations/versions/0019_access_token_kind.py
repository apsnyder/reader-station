from alembic import op
import sqlalchemy as sa

revision = "0019_access_token_kind"
down_revision = "0018_library_refresh"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("agent_credentials", sa.Column("kind", sa.String(3), nullable=False, server_default="mcp"))


def downgrade():
    # API tokens must never become MCP credentials on downgrade.
    op.execute("DELETE FROM agent_credentials WHERE kind = 'api'")
    op.drop_column("agent_credentials", "kind")
