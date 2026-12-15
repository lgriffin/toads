"""Find a crafter: the items each member says they can craft, which every member can search

Revision ID: 0048
Revises: 0047
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0048"
down_revision = "0047"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "member_crafts",
        sa.Column("member_id", sa.Integer(), sa.ForeignKey("members.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("item_id", sa.Integer(), primary_key=True),
        sa.Column("item_name", sa.String(120), nullable=False),
        sa.Column("profession", sa.String(24), nullable=True),
        sa.Column("note", sa.String(200), nullable=True),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_member_crafts_item_id", "member_crafts", ["item_id"])


def downgrade() -> None:
    op.drop_index("ix_member_crafts_item_id", table_name="member_crafts")
    op.drop_table("member_crafts")
