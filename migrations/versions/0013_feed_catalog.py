"""Add the shared feed discovery catalog."""

import json
from pathlib import Path
from urllib.parse import urlsplit

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0013_feed_catalog"
down_revision = "0012_feed_discovery"


def upgrade():
    table = op.create_table(
        "feed_catalog",
        sa.Column("url", sa.String(2048), primary_key=True),
        sa.Column("website", sa.String(2048), nullable=False),
        sa.Column("domain", sa.String(253), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("description", sa.String(500), nullable=False),
        sa.Column("keywords", JSONB(), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
    )
    op.create_index("ix_feed_catalog_domain", "feed_catalog", ["domain"])
    records = json.loads(Path(__file__).with_name("0013_feed_catalog_seed.json").read_text(encoding="utf-8"))
    op.bulk_insert(table, [
        {**record, "domain": urlsplit(record["website"]).hostname.lower().rstrip(".").removeprefix("www."),
         "priority": priority}
        for priority, record in enumerate(records)
    ])


def downgrade():
    op.drop_table("feed_catalog")
