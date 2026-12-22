"""Track Read Later progress and archive membership independently."""

from alembic import op
import sqlalchemy as sa

revision = "0029_library_reading_state"
down_revision = "0028_recent_library_views"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("library_items", sa.Column("reading_state", sa.String(12), nullable=False, server_default="unopened"))
    op.add_column("library_items", sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.false()))
    # A saved feed copy can inherit a position before the reader opens it.
    op.execute("""
        UPDATE library_items AS item SET reading_state = CASE
            WHEN EXISTS (SELECT 1 FROM library_positions AS pos WHERE pos.item_id = item.id
                AND pos.location->>'kind' = 'article' AND (pos.location->>'fraction')::float >= 0.999)
            THEN 'completed' ELSE 'in_progress' END
        WHERE EXISTS (SELECT 1 FROM recent_library_views AS view
                      WHERE view.item_id = item.id AND view.account = item.account)
           OR EXISTS (SELECT 1 FROM library_positions AS pos WHERE pos.item_id = item.id
                      AND (item.feed_item_id IS NULL OR pos.revision > 1))
    """)


def downgrade():
    op.drop_column("library_items", "archived")
    op.drop_column("library_items", "reading_state")
