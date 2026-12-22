"""Allow explicit per-account feed and private storage quotas."""

from alembic import op
import sqlalchemy as sa

revision = "0026_reader_account_quotas"
down_revision = "0025_reader_sign_in_audit"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("reader_accounts", sa.Column("feed_limit", sa.Integer(), nullable=True))
    op.add_column("reader_accounts", sa.Column("storage_limit_mib", sa.Integer(), nullable=True))
    op.create_check_constraint("ck_reader_feed_limit", "reader_accounts", "feed_limit BETWEEN 0 AND 100000")
    op.create_check_constraint("ck_reader_storage_limit", "reader_accounts", "storage_limit_mib BETWEEN 0 AND 1048576")


def downgrade():
    op.drop_constraint("ck_reader_storage_limit", "reader_accounts", type_="check")
    op.drop_constraint("ck_reader_feed_limit", "reader_accounts", type_="check")
    op.drop_column("reader_accounts", "storage_limit_mib")
    op.drop_column("reader_accounts", "feed_limit")
