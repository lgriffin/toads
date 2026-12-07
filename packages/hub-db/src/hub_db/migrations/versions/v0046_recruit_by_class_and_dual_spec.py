"""Recruitment by class and dual spec: a night's officers can list a class for any of its specs (stored with an empty
spec, and an empty role when the class fills several roles), and mark a spec need as a dual-spec recruit with a second
spec of the same class (recruitment_needs.secondary_spec). Applicants can name a dual spec too
(applications.secondary_spec).

Revision ID: 0046
Revises: 0045
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0046"
down_revision = "0045"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("recruitment_needs") as batch:
        batch.add_column(sa.Column("secondary_spec", sa.String(30), nullable=True))
    with op.batch_alter_table("applications") as batch:
        batch.add_column(sa.Column("secondary_spec", sa.String(30), nullable=False, server_default=""))


def downgrade() -> None:
    with op.batch_alter_table("applications") as batch:
        batch.drop_column("secondary_spec")
    with op.batch_alter_table("recruitment_needs") as batch:
        batch.drop_column("secondary_spec")
