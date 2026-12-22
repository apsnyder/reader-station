from alembic import op
import sqlalchemy as sa

revision = "0005_subscription_title"
down_revision = "0004_folders_and_tags"


def upgrade():
    op.add_column("subscriptions", sa.Column("title_override", sa.String(300)))


def downgrade():
    op.drop_column("subscriptions", "title_override")
