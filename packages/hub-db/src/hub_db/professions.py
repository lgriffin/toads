"""Professions (docs/professions.md): the professions each member says they have, and the members officers name as
the guild's crafters for a profession, the people the guild sends its top end recipes to, and the items each member says
they can craft, which every member searches to find a crafter.

Which professions and specialisations exist is the API's catalogue (`toads_api.professions.catalog`); rows here only
name them by id, so the catalogue can change without a migration.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from hub_db.models import Base, _now


class MemberProfession(Base):
    """One profession a member has, with the skill and specialisation they gave, if any."""

    __tablename__ = "member_professions"

    member_id: Mapped[int] = mapped_column(ForeignKey("members.id", ondelete="CASCADE"), primary_key=True)
    profession: Mapped[str] = mapped_column(String(24), primary_key=True)
    skill: Mapped[int | None] = mapped_column(Integer)
    specialisation: Mapped[str | None] = mapped_column(String(32))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class GuildCrafter(Base):
    """A member an officer named as one of the guild's crafters for a profession. A member is only ever named for a
    profession they list, and the row goes when they stop listing it."""

    __tablename__ = "guild_crafters"

    profession: Mapped[str] = mapped_column(String(24), primary_key=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("members.id", ondelete="CASCADE"), primary_key=True)
    # What the guild sends them, in the officer's words ("Flasks and transmutes").
    note: Mapped[str | None] = mapped_column(String(200))
    designated_by: Mapped[int | None] = mapped_column(ForeignKey("members.id", ondelete="SET NULL"))
    designated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class MemberCraft(Base):
    """An item a member says they can craft, picked from the item catalogue (`toads_api.loot.catalogue`). The item's
    name is kept as it was when added, so the listing still reads if the catalogue later drops the item."""

    __tablename__ = "member_crafts"

    member_id: Mapped[int] = mapped_column(ForeignKey("members.id", ondelete="CASCADE"), primary_key=True)
    item_id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    item_name: Mapped[str] = mapped_column(String(120))
    # The profession they craft it with, by catalogue id, if they gave one.
    profession: Mapped[str | None] = mapped_column(String(24))
    # Their own words: "Bring the mats", "Have the recipe on my alt Ribbit".
    note: Mapped[str | None] = mapped_column(String(200))
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
