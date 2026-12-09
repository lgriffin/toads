"""Raid assignments: each raid night's officers keep assignment sheets (groups, notes and a Raid-Helper roster) that
the night's raiders read on the Raid page and the Toad Bot posts to Discord as an image

Revision ID: 0047
Revises: 0046
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0047"
down_revision = "0046"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "assignment_sheets",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("raid_day_id", sa.String(32), nullable=False),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("shared", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("body", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("roster", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("roster_source", sa.String(32), nullable=False, server_default=""),
        sa.Column("roster_imported_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("members.id", ondelete="SET NULL"), nullable=True),
        sa.Column("updated_by", sa.Integer(), sa.ForeignKey("members.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_assignment_sheets_day", "assignment_sheets", ["raid_day_id"])


def downgrade() -> None:
    op.drop_index("ix_assignment_sheets_day", table_name="assignment_sheets")
    op.drop_table("assignment_sheets")
