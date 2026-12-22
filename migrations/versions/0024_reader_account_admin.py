"""Track Reader accounts and reversible administrative suspensions."""
from alembic import op
import sqlalchemy as sa

revision = "0024_reader_account_admin"
down_revision = "0023_resource_guardrails"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "reader_accounts",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(300)),
        sa.Column("last_signed_in_at", sa.DateTime(timezone=True)),
        sa.Column("disabled_at", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "reader_admin_audit",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("actor", sa.String(64), nullable=False),
        sa.Column("target", sa.String(64), nullable=False),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_reader_admin_audit_target", "reader_admin_audit", ["target"])
    op.execute("""
        INSERT INTO reader_accounts (key, name)
        SELECT known.account, latest.name FROM (
            SELECT account FROM browser_sessions WHERE account IS NOT NULL
            UNION SELECT account FROM subscriptions
            UNION SELECT account FROM bookmarks
            UNION SELECT account FROM library_items
            UNION SELECT account FROM agent_credentials
            UNION SELECT account FROM reader_settings
            UNION SELECT account FROM folders
            UNION SELECT account FROM tags
            UNION SELECT account FROM feed_reads
            UNION SELECT account FROM reading_progress
            UNION SELECT account FROM feed_discoveries
        ) AS known
        LEFT JOIN LATERAL (
            SELECT name FROM browser_sessions WHERE account = known.account AND name IS NOT NULL
            ORDER BY expires_at DESC, key LIMIT 1
        ) AS latest ON true
        WHERE known.account <> 'single-user'
    """)


def downgrade():
    op.drop_table("reader_admin_audit")
    op.drop_table("reader_accounts")
