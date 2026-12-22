"""Extend the private Reader audit trail to authentication events."""

from alembic import op
import sqlalchemy as sa

revision = "0025_reader_sign_in_audit"
down_revision = "0024_reader_account_admin"
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column("reader_admin_audit", "actor", existing_type=sa.String(64), nullable=True)
    op.alter_column("reader_admin_audit", "target", existing_type=sa.String(64), nullable=True)
    op.add_column("reader_admin_audit", sa.Column("reason", sa.String(32), nullable=True))
    op.create_index("ix_reader_admin_audit_action_id", "reader_admin_audit", ["action", "id"])


def downgrade():
    # Preserve pre-existing administration events for the older app.
    op.execute("DELETE FROM reader_admin_audit WHERE action IN ('sign_in', 'sign_in_failed', 'sign_out')")
    op.drop_index("ix_reader_admin_audit_action_id", table_name="reader_admin_audit")
    op.drop_column("reader_admin_audit", "reason")
    op.alter_column("reader_admin_audit", "target", existing_type=sa.String(64), nullable=False)
    op.alter_column("reader_admin_audit", "actor", existing_type=sa.String(64), nullable=False)
