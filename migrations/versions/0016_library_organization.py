import sqlalchemy as sa
from alembic import op

revision = "0016_library_organization"
down_revision = "0015_read_later"
branch_labels = None
depends_on = None


def upgrade():
    for table in ("folders", "tags"):
        op.drop_constraint(f"{table}_kind_check", table, type_="check")
        op.alter_column(table, "kind", type_=sa.String(10))
        op.create_check_constraint(f"{table}_kind_check", table, "kind IN ('bookmarks', 'feeds', 'read-later')")

    op.add_column("library_items", sa.Column("folder_id", sa.Uuid()))
    op.create_foreign_key("fk_library_items_folder_id", "library_items", "folders", ["folder_id"], ["id"],
                          ondelete="SET NULL")
    op.create_index("ix_library_items_folder_id", "library_items", ["folder_id"])
    op.create_table(
        "library_tags",
        sa.Column("item_id", sa.Uuid(), sa.ForeignKey("library_items.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("tag_id", sa.Uuid(), sa.ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True),
    )
    op.create_index("ix_library_tags_tag_id", "library_tags", ["tag_id"])


def downgrade():
    if op.get_bind().scalar(sa.text("""
        SELECT EXISTS (SELECT 1 FROM folders WHERE kind = 'read-later')
            OR EXISTS (SELECT 1 FROM tags WHERE kind = 'read-later')
    """)):
        raise RuntimeError("Remove Read Later folders and tags before downgrading.")

    op.drop_table("library_tags")
    op.drop_index("ix_library_items_folder_id", table_name="library_items")
    op.drop_constraint("fk_library_items_folder_id", "library_items", type_="foreignkey")
    op.drop_column("library_items", "folder_id")
    for table in ("folders", "tags"):
        op.drop_constraint(f"{table}_kind_check", table, type_="check")
        op.alter_column(table, "kind", type_=sa.String(9))
        op.create_check_constraint(f"{table}_kind_check", table, "kind IN ('bookmarks', 'feeds')")
