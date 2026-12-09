"""Raid assignments: the sheets a raid night's officers fill in before a raid (who judges, curses, soulstones,
misdirects, kicks and innervates; who heals which tank; who tanks and crowd controls what), each with its own roster
from a Raid-Helper export (docs/assignments.md).

A sheet's groups and roster are JSON the API validates (`toads_api.assignments.service`); which groups exist is the
API's catalogue, not a table, so adding one needs no migration.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, false
from sqlalchemy.orm import Mapped, mapped_column

from hub_db.models import Base, _now


class AssignmentSheet(Base):
    """One raid's assignments for a raid night. Its id is the one officers give the Toad Bot's /postassigns."""

    __tablename__ = "assignment_sheets"
    __table_args__ = (Index("ix_assignment_sheets_day", "raid_day_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    # The raid day's id from config/raid_days.yaml (not a foreign key: raid days are config, not rows).
    raid_day_id: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(120))
    # Shown read only to the night's raiders on the Raid page once its officers share it.
    shared: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # The sheet's notes and its groups' rows and notes, as JSON.
    body: Mapped[str] = mapped_column(Text, default="{}", server_default="{}")
    # Who signed up, as JSON: name, class, spec and role per sign-up, from the last Raid-Helper import.
    roster: Mapped[str] = mapped_column(Text, default="[]", server_default="[]")
    roster_source: Mapped[str] = mapped_column(String(32), default="", server_default="")
    roster_imported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Goes up by one on every save, so an officer saving over a newer save is refused rather than undoing it.
    revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    created_by: Mapped[int | None] = mapped_column(ForeignKey("members.id", ondelete="SET NULL"))
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("members.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
