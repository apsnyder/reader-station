"""Keep separate desktop and mobile preferences for each account."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0034_display_profiles"
down_revision = "0033_library_folder_order"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("reader_settings", sa.Column("device", sa.String(7), nullable=False, server_default="desktop"))
    op.add_column("reader_settings", sa.Column("display", JSONB, nullable=False, server_default="{}"))
    op.create_check_constraint("reader_settings_device", "reader_settings", "device IN ('desktop', 'mobile')")
    op.drop_constraint("reader_settings_pkey", "reader_settings", type_="primary")
    op.create_primary_key("reader_settings_pkey", "reader_settings", ["account", "device"])
    op.execute("""
        INSERT INTO reader_settings (account, device, theme, font_size)
        SELECT account, 'mobile', theme, font_size FROM reader_settings WHERE device = 'desktop'
    """)


def downgrade():
    op.execute("DELETE FROM reader_settings WHERE device = 'mobile'")
    op.drop_constraint("reader_settings_pkey", "reader_settings", type_="primary")
    op.create_primary_key("reader_settings_pkey", "reader_settings", ["account"])
    op.drop_constraint("reader_settings_device", "reader_settings", type_="check")
    op.drop_column("reader_settings", "display")
    op.drop_column("reader_settings", "device")
