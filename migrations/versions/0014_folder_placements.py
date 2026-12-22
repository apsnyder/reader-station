import sqlalchemy as sa
from alembic import op

revision = "0014_folder_placements"
down_revision = "0013_feed_catalog"
branch_labels = None
depends_on = None

PLACEMENTS = (
    ("bookmarks", "url", "uq_bookmarks_account_url", "uq_bookmarks_account_url_folder"),
    ("subscriptions", "source_id", "subscriptions_account_source_id_key", "uq_subscriptions_account_source_folder"),
)


def upgrade():
    for table, identity, previous, current in PLACEMENTS:
        op.drop_constraint(previous, table, type_="unique")
        op.create_unique_constraint(
            current, table, ["account", identity, "folder_id"], postgresql_nulls_not_distinct=True,
        )


def downgrade():
    for table, identity, previous, current in PLACEMENTS:
        if op.get_bind().scalar(sa.text(
            f"SELECT EXISTS (SELECT 1 FROM {table} GROUP BY account, {identity} HAVING count(*) > 1)"
        )):
            raise RuntimeError(f"Remove multiple folder placements from {table} before downgrading.")
        op.create_unique_constraint(previous, table, ["account", identity])
        op.drop_constraint(current, table, type_="unique")
