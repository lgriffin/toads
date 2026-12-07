"""Community tables: posts mirrored both ways with Discord, applications and interview panels, highlight reels,
spotlights, bot outbox.

The API reads and writes them through `toads_api.community.sql_repository.SqlCommunityRepository`.
Enum columns are stored as strings (native_enum=False) so values match the API schemas without a shared import.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from hub_db.models import Base, _now


class CommunityId(Base):
    """One id sequence shared by every community record, so an id names one thing across posts, applications,
    highlights, spotlights and outbox jobs. Works the same on Postgres and SQLite."""

    __tablename__ = "community_ids"

    id: Mapped[int] = mapped_column(primary_key=True)


class CommunityPost(Base):
    """An officer post written on the hub, or a Discord message an officer curated. One row per Discord message."""

    __tablename__ = "community_posts"
    __table_args__ = (UniqueConstraint("discord_message_id", name="uq_post_discord_message"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(Text)
    author_member_id: Mapped[int | None] = mapped_column(ForeignKey("members.id"))
    author_name: Mapped[str] = mapped_column(String(100))
    origin: Mapped[str] = mapped_column(String(16))  # hub | discord
    visibility: Mapped[str] = mapped_column(String(16))  # public | guild | raid_day
    raid_day_id: Mapped[str | None] = mapped_column(String(32), index=True)
    status: Mapped[str] = mapped_column(String(16), default="pending_review", index=True)
    pinned: Mapped[bool] = mapped_column(Boolean, default=False)
    publish_to_discord: Mapped[bool] = mapped_column(Boolean, default=False)
    discord_channel_id: Mapped[int | None] = mapped_column(BigInteger)
    discord_message_id: Mapped[int | None] = mapped_column(BigInteger)
    edited_since_review: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Application(Base):
    """Someone asking to raid with the guild. Personal data kept to what officers need: no age, email or real name."""

    __tablename__ = "applications"

    id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("members.id"), index=True)
    character_name: Mapped[str] = mapped_column(String(24))
    class_name: Mapped[str] = mapped_column(String(20))
    spec: Mapped[str] = mapped_column(String(30))
    # A second spec they would also play (dual spec); empty when they named none.
    secondary_spec: Mapped[str] = mapped_column(String(30), default="", server_default="")
    role: Mapped[str] = mapped_column(String(8))
    secondary_role: Mapped[str | None] = mapped_column(String(8))
    why_toads: Mapped[str] = mapped_column(Text, default="", server_default="")
    raid_days: Mapped[list[str]] = mapped_column(JSON, default=list)  # empty: any day
    experience: Mapped[str] = mapped_column(Text)
    availability: Mapped[str] = mapped_column(String(300), default="")
    logs_url: Mapped[str | None] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(16), default="applied", index=True)
    interview_channel_id: Mapped[int | None] = mapped_column(BigInteger)
    # Why the Toad Bot could not open the interview room, until a room opens.
    interview_room_error: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ApplicationEvent(Base):
    """Every status change on an application, with who made it. Never deleted."""

    __tablename__ = "application_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id"), index=True)
    actor_member_id: Mapped[int] = mapped_column(ForeignKey("members.id"))
    from_status: Mapped[str | None] = mapped_column(String(16))
    to_status: Mapped[str] = mapped_column(String(16))
    note: Mapped[str] = mapped_column(String(500), default="")
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ApplicationNote(Base):
    """An officer's note on an application before the decision, or the Toad Bot's word on acting on it
    (author_member_id None). Officers only; never shown to the applicant."""

    __tablename__ = "application_notes"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id"), index=True)
    author_member_id: Mapped[int | None] = mapped_column(ForeignKey("members.id", ondelete="SET NULL"))
    body: Mapped[str] = mapped_column(Text)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class RecruitmentNeed(Base):
    """One spec or class a raid night is recruiting. An empty spec is any spec of the class, and an empty role a class
    whose specs fill several roles; secondary_spec is a dual-spec recruit's second spec of the same class."""

    __tablename__ = "recruitment_needs"

    id: Mapped[int] = mapped_column(primary_key=True)
    class_name: Mapped[str] = mapped_column(String(20))
    spec: Mapped[str] = mapped_column(String(30))
    secondary_spec: Mapped[str | None] = mapped_column(String(30))
    role: Mapped[str] = mapped_column(String(8))
    priority: Mapped[str] = mapped_column(String(8))
    raid_days: Mapped[list[str]] = mapped_column(JSON, default=list)


class InterviewPanelist(Base):
    """One Discord member on a raid night's interview panel: the Toad Bot adds them to the interview room of everyone
    who applies for that night (docs/recruitment.md). Not a members row: interviewers need not have used the hub."""

    __tablename__ = "interview_panelists"
    __table_args__ = (UniqueConstraint("raid_day_id", "discord_user_id", name="uq_interview_panelist"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    # The raid day's id from config/raid_days.yaml (not a foreign key: raid days are config, not rows).
    raid_day_id: Mapped[str] = mapped_column(String(32), index=True)
    discord_user_id: Mapped[int] = mapped_column(BigInteger)
    username: Mapped[str] = mapped_column(String(32))
    # Their server name when they were added, so the panel reads well without asking Discord each time.
    display_name: Mapped[str] = mapped_column(String(100))
    position: Mapped[int] = mapped_column(default=0)
    added_by: Mapped[int | None] = mapped_column(ForeignKey("members.id", ondelete="SET NULL"))
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Highlight(Base):
    """A clip on an allowlisted host. Only (provider, clip_id) is stored; embed URLs are rebuilt from them."""

    __tablename__ = "highlights"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(120))
    provider: Mapped[str] = mapped_column(String(16))
    clip_id: Mapped[str] = mapped_column(String(100))
    submitted_by: Mapped[int] = mapped_column(ForeignKey("members.id"), index=True)
    raid_id: Mapped[str | None] = mapped_column(String(64))
    boss: Mapped[str | None] = mapped_column(String(60))
    visibility: Mapped[str] = mapped_column(String(16), default="guild")
    status: Mapped[str] = mapped_column(String(16), default="submitted", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Spotlight(Base):
    """An officer-written feature on a member. It is published only while its member's consent stands."""

    __tablename__ = "spotlights"

    id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("members.id"), index=True)
    character_name: Mapped[str] = mapped_column(String(24))
    class_name: Mapped[str] = mapped_column(String(20))
    headline: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(Text)
    written_by: Mapped[int] = mapped_column(ForeignKey("members.id"))
    consent: Mapped[str] = mapped_column(String(16), default="pending")
    status: Mapped[str] = mapped_column(String(16), default="draft")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class BotOutbox(Base):
    """Work for the bot (open or lock an interview room, post or edit a message). The bot polls and acks."""

    __tablename__ = "bot_outbox"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(32))
    payload: Mapped[dict[str, object]] = mapped_column(JSON)
    done: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
