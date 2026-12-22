from alembic import op
import sqlalchemy as sa

revision = "0023_resource_guardrails"
down_revision = "0022_virtual_feed_images"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index("ix_feed_items_private_restore_account", "feed_items", ["restore_account"],
                    postgresql_where=sa.text("restore_account <> ''"))
    op.create_table(
        "reader_operation_budgets",
        sa.Column("account", sa.String(64), primary_key=True),
        sa.Column("operation", sa.String(32), primary_key=True),
        sa.Column("bucket", sa.BigInteger(), nullable=False),
        sa.Column("used", sa.Integer(), nullable=False),
    )


def downgrade():
    op.drop_index("ix_feed_items_private_restore_account", table_name="feed_items")
    op.drop_table("reader_operation_budgets")
