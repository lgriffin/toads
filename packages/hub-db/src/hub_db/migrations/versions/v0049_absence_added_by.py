"""Absences an officer adds on a member's behalf: who added it

Revision ID: 0049
Revises: 0048
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0049"
down_revision = "0048"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("member_absences") as batch:
        batch.add_column(
            sa.Column(
                "added_by",
                sa.Integer(),
                sa.ForeignKey("members.id", ondelete="SET NULL", name="fk_member_absences_added_by"),
                nullable=True,
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("member_absences") as batch:
        batch.drop_column("added_by")
