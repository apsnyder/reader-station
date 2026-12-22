from alembic import op
import sqlalchemy as sa

revision = "0004_folders_and_tags"
down_revision = "0003_feed_ingestion"


def upgrade():
    op.create_table(
        "folders",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("account", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(9), nullable=False),
        sa.Column("parent_id", sa.Uuid(), sa.ForeignKey("folders.id", ondelete="RESTRICT")),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("name_key", sa.String(240), nullable=False),
        sa.CheckConstraint("kind IN ('bookmarks', 'feeds')"),
        sa.UniqueConstraint("account", "kind", "parent_id", "name_key", name="uq_folders_sibling",
                            postgresql_nulls_not_distinct=True),
    )
    op.create_index("ix_folders_parent_id", "folders", ["parent_id"])
    op.create_table(
        "tags",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("account", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(9), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("name_key", sa.String(240), nullable=False),
        sa.CheckConstraint("kind IN ('bookmarks', 'feeds')"),
        sa.UniqueConstraint("account", "kind", "name_key", name="uq_tags_name"),
    )
    for name in ("bookmarks", "subscriptions"):
        op.add_column(name, sa.Column("folder_id", sa.Uuid()))
        op.create_foreign_key(f"fk_{name}_folder_id", name, "folders", ["folder_id"], ["id"], ondelete="SET NULL")
        op.create_index(f"ix_{name}_folder_id", name, ["folder_id"])
    for table, target in (("bookmark_tags", "bookmarks"), ("subscription_tags", "subscriptions")):
        op.create_table(
            table,
            sa.Column("item_id", sa.Uuid(), sa.ForeignKey(f"{target}.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("tag_id", sa.Uuid(), sa.ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True),
        )
        op.create_index(f"ix_{table}_tag_id", table, ["tag_id"])


def downgrade():
    op.drop_table("subscription_tags")
    op.drop_table("bookmark_tags")
    for table in ("subscriptions", "bookmarks"):
        op.drop_index(f"ix_{table}_folder_id", table_name=table)
        op.drop_constraint(f"fk_{table}_folder_id", table, type_="foreignkey")
        op.drop_column(table, "folder_id")
    op.drop_table("tags")
    op.drop_table("folders")
