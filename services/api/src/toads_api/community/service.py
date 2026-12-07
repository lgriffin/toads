"""Community rules: what may change and how. Who may ask is decided before this, in the route dependencies.

Arguments named `scope` are the raid day a route is working in (None for guild-wide routes). Items outside that
scope are reported as missing so ids do not leak across raid days. Audiences are passed in as data (the raid days
a viewer belongs to), never as a Principal, so this module has no view of roles or permissions.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from toads_api.community import recruitment, story
from toads_api.community.clips import parse_clip_url
from toads_api.community.config import CommunityConfig
from toads_api.community.repository import AuditRecord, CommunityRepository, Payload
from toads_api.community.schemas import (
    Application,
    ApplicationCreate,
    ApplicationEvent,
    ApplicationNote,
    ApplicationStatus,
    CurationAction,
    Decision,
    DecisionBoard,
    DecisionCard,
    DeskSummary,
    DiscordMessageIn,
    Highlight,
    HighlightAction,
    HighlightCreate,
    HighlightStatus,
    Interviewer,
    InterviewPanel,
    NeedPick,
    NightNeed,
    NightNeeds,
    OutboxAck,
    OutboxJob,
    OutboxKind,
    Post,
    PostCreate,
    PostOrigin,
    PostStatus,
    PublicStory,
    RaidNight,
    RecruitmentNeed,
    Spotlight,
    SpotlightConsent,
    SpotlightCreate,
    SpotlightStatus,
    Visibility,
)
from toads_api.comps.catalog import CLASSES, SPECS


class CommunityError(Exception):
    status_code = 400


class NotFound(CommunityError):
    status_code = 404


class Conflict(CommunityError):
    status_code = 409


class Invalid(CommunityError):
    status_code = 422


class Forbidden(CommunityError):
    """Refusals decided in the route layer (tier checks) use this too, so every refusal has one shape."""

    status_code = 403


@dataclass(frozen=True)
class RaidDayDirectory:
    """The raid days and the Discord roles that run them: the only guild structure the rules need."""

    day_ids: frozenset[str] = frozenset()
    global_officer_roles: tuple[int, ...] = ()
    officer_roles: dict[str, tuple[int, ...]] = field(default_factory=dict)
    # Each day's name by id, in config order: the nights the recruit page offers.
    day_names: dict[str, str] = field(default_factory=dict)
    # The roles a super admin tied to each night's Officer badge, read when a room is requested since ties change live.
    badge_officer_roles: Callable[[], Mapping[str, Collection[int]]] = lambda: {}
    # The roles that make someone a night's raider: the config's raider_roles, and the roles a super admin tied to the
    # night's Toad badge (read live too). Accepting an applicant gives them these.
    raider_roles: dict[str, tuple[int, ...]] = field(default_factory=dict)
    badge_raider_roles: Callable[[], Mapping[str, Collection[int]]] = lambda: {}

    def officer_role_ids(self, days: list[str]) -> list[int]:
        """Roles that may see an interview room: the global tier plus the officers of the days applied for, from the
        config and the nights' Officer badges. An application for no night is the global tier's alone."""
        ids = set(self.global_officer_roles)
        for roles_by_day in (self.officer_roles, self.badge_officer_roles()):
            for day, roles in roles_by_day.items():
                if day in days:
                    ids.update(roles)
        return sorted(ids)

    def raider_role_ids(self, day: str) -> list[int]:
        """The Discord roles an applicant accepted for this night is given."""
        return sorted({*self.raider_roles.get(day, ()), *self.badge_raider_roles().get(day, ())})


@dataclass(frozen=True)
class Audience:
    """Who is reading: signed in or not, and which raid days' content they may see (None: every day)."""

    signed_in: bool
    days: frozenset[str] | None = frozenset()

    def sees_day(self, day: str | None) -> bool:
        return self.days is None or day in self.days


PUBLIC_AUDIENCE = Audience(signed_in=False)

_MENTION = re.compile(r"@(everyone|here)", re.IGNORECASE)
ACTIVE = frozenset({ApplicationStatus.APPLIED, ApplicationStatus.INTERVIEWING, ApplicationStatus.TRIAL_OFFERED})
HIGHLIGHT_QUEUE_CAP = 5


def defang_mentions(text: str) -> str:
    """Break @everyone / @here so mirrored text can never ping the server, whatever the bot's mention settings."""
    return _MENTION.sub(lambda m: "@​" + m.group(1), text)


def _now() -> datetime:
    return datetime.now(UTC)


def _title_from(content: str) -> str:
    first = content.strip().splitlines()[0].strip().lstrip("#").strip() or "Post from Discord"
    return (first[:117] + "...") if len(first) > 120 else first


@dataclass
class CommunityService:
    repo: CommunityRepository
    config: CommunityConfig = field(default_factory=CommunityConfig)
    raid_days: RaidDayDirectory = field(default_factory=RaidDayDirectory)
    clock: Callable[[], datetime] = _now

    # ----------------------------------------------------------------- helpers

    def name_of(self, member_id: int) -> str:
        card = self.repo.member(member_id)
        return card.display_name if card else f"Member {member_id}"

    def _audit(self, actor_id: int, action: str, target: str, scope: str | None) -> None:
        self.repo.record_audit(AuditRecord(actor_id, action, target, scope, self.clock()))

    def _enqueue(self, kind: OutboxKind, payload: Payload) -> OutboxJob:
        return self.repo.enqueue(kind, payload, self.clock())

    # ------------------------------------------------------------------- posts

    def can_see_post(self, post: Post, audience: Audience) -> bool:
        if post.status is not PostStatus.PUBLISHED:
            return False
        if post.visibility is Visibility.PUBLIC:
            return True
        if not audience.signed_in:
            return False
        return post.visibility is Visibility.GUILD or audience.sees_day(post.raid_day)

    def feed(self, audience: Audience) -> list[Post]:
        visible = [p for p in self.repo.posts() if self.can_see_post(p, audience)]
        visible.sort(key=lambda p: p.published_at or p.created_at, reverse=True)
        visible.sort(key=lambda p: not p.pinned)  # stable: pinned first, newest first within each group
        return visible

    def create_post(self, actor_id: int, scope: str | None, data: PostCreate) -> Post:
        if scope is None and data.visibility is Visibility.RAID_DAY:
            raise Invalid("A raid-day post is written from that raid day's officer page")
        now = self.clock()
        post = Post(
            id=self.repo.next_id(),
            title=data.title,
            body=data.body,
            author_name=self.name_of(actor_id),
            author_id=actor_id,
            origin=PostOrigin.HUB,
            visibility=Visibility.RAID_DAY if scope is not None else data.visibility,
            raid_day=scope,
            status=PostStatus.PUBLISHED,
            pinned=data.pinned,
            publish_to_discord=data.publish_to_discord,
            created_at=now,
            published_at=now,
        )
        if data.publish_to_discord:
            channel = self.config.post_channels.get(scope or "guild")
            if channel is not None:
                post.discord_channel_id = channel
                self._enqueue(OutboxKind.POST_MESSAGE, {"post_id": post.id, "channel_id": channel})
        self.repo.save_post(post)
        self._audit(actor_id, "post.create", f"post:{post.id}", scope)
        return post

    def update_post(self, actor_id: int, scope: str | None, post_id: int, data: PostCreate) -> Post:
        post = self._post_in_scope(post_id, scope)
        if post.origin is not PostOrigin.HUB:
            raise Conflict("Posts mirrored from Discord are edited in Discord")
        if scope is None:
            if data.visibility is Visibility.RAID_DAY:
                raise Invalid("A raid-day post is written from that raid day's officer page")
            post.visibility = data.visibility
        post.title, post.body, post.pinned = data.title, data.body, data.pinned
        self.repo.save_post(post)
        self._audit(actor_id, "post.update", f"post:{post.id}", scope)
        if post.discord_message_id is not None and post.discord_channel_id is not None:
            self._enqueue(
                OutboxKind.EDIT_MESSAGE,
                {"post_id": post.id, "channel_id": post.discord_channel_id, "message_id": post.discord_message_id},
            )
        return post

    def _post_in_scope(self, post_id: int, scope: str | None) -> Post:
        post = self.repo.get_post(post_id)
        if post is None or post.raid_day != scope:
            raise NotFound("No such post")
        return post

    def ingest_discord_message(self, msg: DiscordMessageIn) -> Post | None:
        """Offer a Discord message to the hub. It waits for an officer; nothing from Discord publishes by itself."""
        channel = self.config.mirrored(msg.channel_id)
        if channel is None:
            raise Forbidden("That channel is not mirrored")
        content = defang_mentions(msg.content.strip())
        existing = self.repo.post_for_discord_message(msg.message_id)
        if existing is not None:
            if not content:
                return existing
            existing.title, existing.body = _title_from(content), content
            if existing.status is PostStatus.PUBLISHED:
                existing.edited_since_review = True
                # An edit after review must not reach the outside world unseen.
                if existing.visibility is Visibility.PUBLIC:
                    existing.status = PostStatus.PENDING_REVIEW
            self.repo.save_post(existing)
            return existing
        if not content:
            return None
        post = Post(
            id=self.repo.next_id(),
            title=_title_from(content),
            body=content,
            author_name=msg.author_name,
            origin=PostOrigin.DISCORD,
            visibility=Visibility.RAID_DAY if channel.raid_day else Visibility.GUILD,
            raid_day=channel.raid_day,
            status=PostStatus.PENDING_REVIEW,
            discord_channel_id=msg.channel_id,
            discord_message_id=msg.message_id,
            created_at=msg.created_at,
        )
        self.repo.save_post(post)
        return post

    def discord_message_deleted(self, message_id: int) -> None:
        """Deleting in Discord takes the post down from the hub too."""
        post = self.repo.post_for_discord_message(message_id)
        if post is not None and post.origin is PostOrigin.DISCORD:
            post.status = PostStatus.HIDDEN
            self.repo.save_post(post)

    def curation_queue(self, scope: str | None) -> list[Post]:
        return sorted(
            (p for p in self.repo.posts() if p.status is PostStatus.PENDING_REVIEW and p.raid_day == scope),
            key=lambda p: p.created_at,
        )

    def curate(
        self,
        actor_id: int,
        scope: str | None,
        post_id: int,
        action: CurationAction,
        visibility: Visibility | None = None,
    ) -> Post:
        post = self._post_in_scope(post_id, scope)
        if post.status is not PostStatus.PENDING_REVIEW:
            raise Conflict("That post is not waiting for review")
        if action is CurationAction.HIDE:
            post.status = PostStatus.HIDDEN
        else:
            visibility = visibility or post.visibility
            if scope is None and visibility is Visibility.RAID_DAY:
                raise Invalid("Guild-wide posts are public or guild")
            post.visibility = visibility
            post.status = PostStatus.PUBLISHED
            post.edited_since_review = False
            post.published_at = self.clock()
        self.repo.save_post(post)
        self._audit(actor_id, f"post.curate.{action.value}", f"post:{post.id}", scope)
        return post

    # ------------------------------------------------------------ applications

    @staticmethod
    def _check_specs(data: ApplicationCreate) -> None:
        """An applicant's specs are optional; any they give must be their class's, and a dual spec a second one."""
        if data.secondary_spec and not data.spec:
            raise Invalid("Pick your primary spec before a dual spec")
        if data.secondary_spec and data.secondary_spec == data.spec:
            raise Invalid("Your dual spec must differ from your primary spec")
        for spec in (data.spec, data.secondary_spec):
            if spec and recruitment.spec_for(data.class_name, spec) is None:
                raise Invalid("Pick specs of your own class")

    def apply(self, member_id: int, data: ApplicationCreate) -> Application:
        mine = [a for a in self.repo.applications() if a.member_id == member_id]
        if any(a.status in recruitment.OPEN for a in mine):
            raise Conflict("You already have an open application")
        cutoff = self.clock() - timedelta(days=recruitment.REAPPLY_COOLDOWN_DAYS)
        if any(a.status is ApplicationStatus.DECLINED and a.events[-1].at > cutoff for a in mine):
            raise Conflict(f"You can apply again {recruitment.REAPPLY_COOLDOWN_DAYS} days after a decision")
        self._check_spam_guards(member_id, mine)
        if set(data.raid_days) - self.raid_days.day_ids:
            raise Invalid("Unknown raid day")
        if data.logs_url is not None and not recruitment.valid_logs_url(data.logs_url):
            raise Invalid("Logs link must be an https link to warcraftlogs.com")
        if data.secondary_role is not None and data.secondary_role == data.role:
            raise Invalid("Your secondary role must differ from your primary role")
        self._check_specs(data)
        now = self.clock()
        name = self.name_of(member_id)
        app = Application(
            id=self.repo.next_id(),
            member_id=member_id,
            applicant_name=name,
            character_name=data.character_name,
            class_name=data.class_name,
            spec=data.spec,
            secondary_spec=data.secondary_spec,
            role=data.role,
            secondary_role=data.secondary_role,
            why_toads=data.why_toads,
            raid_days=sorted(set(data.raid_days)),
            experience=data.experience,
            availability=data.availability,
            logs_url=data.logs_url,
            status=ApplicationStatus.APPLIED,
            events=[
                ApplicationEvent(
                    at=now, actor_id=member_id, actor_name=name, from_status=None, to_status=ApplicationStatus.APPLIED
                )
            ],
            created_at=now,
        )
        self.repo.save_application(app)
        if self.interviewers_for(app.raid_days):
            # The interviewers see every applicant, so the room opens now rather than waiting for an officer.
            self._move(app, ApplicationStatus.INTERVIEWING, member_id, "Interview room opened on applying")
            self._request_room(app)
            self._audit(member_id, "application.interview_room", f"application:{app.id}", None)
        return app

    def _check_spam_guards(self, member_id: int, mine: list[Application]) -> None:
        now = self.clock()
        card = self.repo.member(member_id)
        if card is not None:
            ready = recruitment.discord_account_created(card.discord_user_id) + timedelta(
                days=recruitment.MIN_DISCORD_ACCOUNT_AGE_DAYS
            )
            if ready > now:
                # 409 like the other "not yet" refusals; the recruit page reads 403 as "not in the Discord".
                raise Conflict(
                    f"Your Discord account needs to be {recruitment.MIN_DISCORD_ACCOUNT_AGE_DAYS} days old to apply; "
                    f"try again on {ready:%d %B}"
                )
        window = now - timedelta(days=recruitment.APPLICATION_WINDOW_DAYS)
        if sum(a.created_at > window for a in mine) >= recruitment.APPLICATION_LIMIT:
            raise Conflict(
                f"You have sent {recruitment.APPLICATION_LIMIT} applications this week; "
                "talk to an officer in Discord or try again later"
            )

    def discord_id_of(self, member_id: int) -> int:
        """The Discord account a hub member signed in with, so the route can check they are still in the server."""
        card = self.repo.member(member_id)
        if card is None:
            raise Conflict("Sign in to the hub with Discord before applying")
        return card.discord_user_id

    def my_applications(self, member_id: int) -> list[Application]:
        mine = [a for a in self.repo.applications() if a.member_id == member_id]
        return sorted(mine, key=lambda a: a.created_at, reverse=True)

    def applications_for(self, scope: str | None) -> list[Application]:
        """A raid day's applications are those that name that day; None is every application. One that names no night
        is the global tier's alone, like a claim on no night, so no night's officers see what another night decides."""
        return sorted(
            (a for a in self.repo.applications() if scope is None or scope in a.raid_days),
            key=lambda a: a.created_at,
        )

    def _application_in_scope(self, app_id: int, scope: str | None) -> Application:
        app = self.repo.get_application(app_id)
        if app is None or (scope is not None and scope not in app.raid_days):
            raise NotFound("No such application")
        return app

    def _move(self, app: Application, to: ApplicationStatus, actor_id: int, note: str) -> None:
        if not recruitment.can_transition(app.status, to):
            raise Conflict(f"An application that is {app.status.value} cannot become {to.value}")
        app.events.append(
            ApplicationEvent(
                at=self.clock(),
                actor_id=actor_id,
                actor_name=self.name_of(actor_id),
                from_status=app.status,
                to_status=to,
                note=note,
            )
        )
        app.status = to
        self.repo.save_application(app)
        if to in recruitment.FINAL and app.interview_channel_id is not None:
            self._close_room(app, self._discord_id(app))

    def _close_room(self, app: Application, discord_user_id: int) -> None:
        """A closed application's room: a declined applicant's is deleted, so nothing lingers in the Interviews
        category; any other is locked, so the applicant can read it and the officers keep the transcript."""
        self._enqueue(
            OutboxKind.CLOSE_INTERVIEW_ROOM
            if app.status is ApplicationStatus.DECLINED
            else OutboxKind.LOCK_INTERVIEW_ROOM,
            {"application_id": app.id, "channel_id": app.interview_channel_id, "discord_user_id": discord_user_id},
        )

    def _discord_id(self, app: Application) -> int:
        card = self.repo.member(app.member_id)
        if card is None:
            raise Conflict("The applicant has not logged in to the hub")
        return card.discord_user_id

    def transition(
        self, actor_id: int, scope: str | None, app_id: int, to: ApplicationStatus, note: str
    ) -> Application:
        app = self._application_in_scope(app_id, scope)
        self._move(app, to, actor_id, note)
        self._audit(actor_id, f"application.{to.value}", f"application:{app.id}", scope)
        return app

    def withdraw(self, member_id: int, app_id: int) -> Application:
        app = self.repo.get_application(app_id)
        if app is None or app.member_id != member_id:
            raise NotFound("No such application")
        self._move(app, ApplicationStatus.WITHDRAWN, member_id, "")
        return app

    def open_interview_room(self, actor_id: int, scope: str | None, app_id: int) -> Application:
        """Ask the bot for a private channel with the applicant and the officers who will decide."""
        app = self._application_in_scope(app_id, scope)
        pending = any(
            j.kind is OutboxKind.CREATE_INTERVIEW_ROOM and j.payload.get("application_id") == app.id and not j.done
            for j in self.repo.jobs()
        )
        if app.interview_channel_id is not None or pending:
            raise Conflict("An interview room is already open or on its way")
        if app.status is ApplicationStatus.APPLIED:
            self._move(app, ApplicationStatus.INTERVIEWING, actor_id, "Interview room opened")
        elif app.status is not ApplicationStatus.INTERVIEWING:
            raise Conflict("Interview rooms are for applications being interviewed")
        self._request_room(app)
        self._audit(actor_id, "application.interview_room", f"application:{app.id}", scope)
        return app

    def _request_room(self, app: Application) -> None:
        """The bot's job for a private room: the applicant plus the interviewers when there are any, else the
        officers of the days applied for and the global tier. The answers ride along so the room opens with them."""
        interviewers = self.interviewers_for(app.raid_days)
        if app.interview_room_error is not None:
            app.interview_room_error = None
            self.repo.save_application(app)
        self._enqueue(
            OutboxKind.CREATE_INTERVIEW_ROOM,
            {
                "application_id": app.id,
                "discord_user_id": self._discord_id(app),
                "character_name": app.character_name,
                "category_id": self.config.interview_category_id,
                "officer_role_ids": [] if interviewers else self.raid_days.officer_role_ids(app.raid_days),
                "interviewers": interviewers,
                "class_name": app.class_name,
                "spec": app.spec,
                "secondary_spec": app.secondary_spec,
                "role": app.role.value,
                "secondary_role": app.secondary_role.value if app.secondary_role else None,
                "why_toads": app.why_toads,
            },
        )

    # -------------------------------------------------------- interview panels

    def raid_nights(self) -> list[RaidNight]:
        """The nights someone can apply for, in config order."""
        return [RaidNight(id=day, name=name) for day, name in self.raid_days.day_names.items()]

    def interviewers_for(self, raid_days: list[str]) -> list[str]:
        """Who interviews an applicant for these nights: those nights' panels, as Discord user ids. When none of them
        has a panel (or no night was chosen), the community config's interviewers; empty means officers open rooms."""
        named = [i.discord_user_id for day in raid_days for i in self.repo.interview_panel(day)]
        return list(dict.fromkeys(named)) or list(self.config.interviewers)

    def _night(self, scope: str) -> str:
        if scope not in self.raid_days.day_ids:
            raise NotFound("No such raid day")
        return scope

    def interview_panel(self, scope: str) -> InterviewPanel:
        day = self._night(scope)
        return InterviewPanel(
            raid_day=day, interviewers=self.repo.interview_panel(day), fallback=list(self.config.interviewers)
        )

    def add_interviewer(self, actor_id: int, scope: str, who: Interviewer) -> InterviewPanel:
        panel = self.repo.interview_panel(self._night(scope))
        if any(i.discord_user_id == who.discord_user_id for i in panel):
            raise Conflict(f"{who.display_name} is already on this night's panel")
        if len(panel) >= recruitment.PANEL_LIMIT:
            raise Conflict(f"A panel holds {recruitment.PANEL_LIMIT} interviewers; remove someone first")
        self.repo.set_interview_panel(scope, [*panel, who], actor_id)
        self._audit(actor_id, "recruitment.panel_add", f"discord_user:{who.discord_user_id}", scope)
        return self.interview_panel(scope)

    def remove_interviewer(self, actor_id: int, scope: str, discord_user_id: str) -> InterviewPanel:
        panel = self.repo.interview_panel(self._night(scope))
        rest = [i for i in panel if i.discord_user_id != discord_user_id]
        if len(rest) == len(panel):
            raise NotFound("They are not on this night's panel")
        self.repo.set_interview_panel(scope, rest, actor_id)
        self._audit(actor_id, "recruitment.panel_remove", f"discord_user:{discord_user_id}", scope)
        return self.interview_panel(scope)

    # ----------------------------------------------------------------- decisions

    def decisions(self, scope: str) -> DecisionBoard:
        """A raid night's Decisions panel: open applications for the night (or for any night), oldest first, and what
        was decided over the last few days, newest first, each with the officers' notes."""
        day = self._night(scope)
        apps = self.applications_for(day)
        cutoff = self.clock() - timedelta(days=recruitment.DECIDED_WINDOW_DAYS)
        waiting = [a for a in apps if a.status in recruitment.OPEN]
        decided = sorted(
            (a for a in apps if a.status in recruitment.FINAL and a.events[-1].at > cutoff),
            key=lambda a: a.events[-1].at,
            reverse=True,
        )
        notes: dict[int, list[ApplicationNote]] = {}
        for note in self.repo.notes([a.id for a in [*waiting, *decided]]):
            notes.setdefault(note.application_id, []).append(note)
        return DecisionBoard(
            raid_day=day,
            waiting=[DecisionCard(application=a, notes=notes.get(a.id, [])) for a in waiting],
            decided=[
                DecisionCard(application=a, notes=notes.get(a.id, []), decided_at=a.events[-1].at) for a in decided
            ],
        )

    def _note(self, app: Application, author_id: int | None, body: str) -> ApplicationNote:
        note = ApplicationNote(
            id=self.repo.next_id(),
            application_id=app.id,
            author_id=author_id,
            author_name=None if author_id is None else self.name_of(author_id),
            body=body,
            at=self.clock(),
        )
        self.repo.save_note(note)
        return note

    def add_note(self, actor_id: int, scope: str, app_id: int, body: str) -> ApplicationNote:
        """Any officer of the night may note an application while it waits; a decided one is closed to notes."""
        app = self._application_in_scope(app_id, self._night(scope))
        if app.status not in recruitment.OPEN:
            raise Conflict("This application has been decided; notes are closed")
        note = self._note(app, actor_id, body)
        self._audit(actor_id, "application.note", f"application:{app.id}", scope)
        return note

    def decide(self, actor_id: int, scope: str, app_id: int, decision: Decision) -> Application:
        """Reject: the application is declined and its interview room deleted. Accept: it is accepted for this night,
        its room locked, and the Toad Bot gives the applicant the night's raider roles and welcomes them."""
        day = self._night(scope)
        app = self._application_in_scope(app_id, day)
        if app.status not in recruitment.OPEN:
            raise Conflict(f"This application is already {app.status.value}")
        night = self.raid_days.day_names.get(day, day)
        if decision is Decision.REJECT:
            self._move(app, ApplicationStatus.DECLINED, actor_id, "")
        else:
            self._move(app, ApplicationStatus.ACCEPTED, actor_id, f"Accepted for {night}")
            self._welcome(app, day, night)
        self._audit(actor_id, f"application.{app.status.value}", f"application:{app.id}", scope)
        return app

    def _welcome(self, app: Application, day: str, night: str) -> None:
        roles = self.raid_days.raider_role_ids(day)
        if not roles:
            self._note(
                app,
                None,
                f"No Discord role is set for {night} raiders, so give {app.character_name} theirs by hand. A super "
                f"admin can tie one to the {night} Toad badge on the Admin page.",
            )
        if roles or app.interview_channel_id is not None:
            self._enqueue(
                OutboxKind.WELCOME_RECRUIT,
                {
                    "application_id": app.id,
                    "discord_user_id": self._discord_id(app),
                    "character_name": app.character_name,
                    "night": night,
                    "role_ids": roles,
                    "channel_id": app.interview_channel_id,
                },
            )

    def _welcome_in_late_room(self, app: Application) -> None:
        """Accepted before the bot had built the room: the roles went out with the decision, the welcome follows."""
        sent = [
            j
            for j in self.repo.jobs()
            if j.kind is OutboxKind.WELCOME_RECRUIT and j.payload.get("application_id") == app.id
        ]
        if sent and not any(j.payload.get("channel_id") for j in sent):
            self._enqueue(
                OutboxKind.WELCOME_RECRUIT, {**sent[0].payload, "role_ids": [], "channel_id": app.interview_channel_id}
            )

    def _note_welcome(self, job: OutboxJob, error: str | None) -> None:
        """The Toad Bot's word on an accepted applicant, as a note officers see on the Decisions panel."""
        app = self.repo.get_application(int(str(job.payload["application_id"])))
        if app is None:
            return
        night = job.payload.get("night")
        if error is not None:
            self._note(app, None, f"Could not welcome {app.character_name} for {night}: {error}")
        elif job.payload.get("role_ids"):
            self._note(app, None, f"Gave {app.character_name} the {night} raider role in Discord.")
        else:
            self._note(app, None, f"Welcomed {app.character_name} in their interview room.")

    # ------------------------------------------------------------------ outbox

    def pending_jobs(self) -> list[OutboxJob]:
        return [j for j in self.repo.jobs() if not j.done]

    def ack(self, job_id: int, ack: OutboxAck) -> OutboxJob:
        job = self.repo.get_job(job_id)
        if job is None:
            raise NotFound("No such job")
        if job.done:
            return job  # acks are idempotent: a bot that reconnects may ack twice
        # Apply the ack before marking the job done: if this fails part way the bot retries it, and a repeated lock
        # is harmless where a lost one leaves a closed room writable.
        if job.kind is OutboxKind.CREATE_INTERVIEW_ROOM and ack.error is not None:
            # The bot gave up on this room: say why on the application, so the applicant and the officers see it and
            # an officer can ask for the room again once the cause is fixed.
            app = self.repo.get_application(int(str(job.payload["application_id"])))
            if app is not None and app.interview_channel_id is None:
                app.interview_room_error = ack.error
                self.repo.save_application(app)
        elif job.kind is OutboxKind.CREATE_INTERVIEW_ROOM and ack.channel_id is not None:
            app = self.repo.get_application(int(str(job.payload["application_id"])))
            if app is not None:
                app.interview_channel_id = ack.channel_id
                app.interview_room_error = None
                self.repo.save_application(app)
                if app.status in recruitment.FINAL:
                    # Closed while the bot was still building the room: close it now, as _move would have.
                    self._close_room(app, int(str(job.payload["discord_user_id"])))
                if app.status is ApplicationStatus.ACCEPTED:
                    self._welcome_in_late_room(app)
        elif job.kind is OutboxKind.WELCOME_RECRUIT:
            self._note_welcome(job, ack.error)
        elif job.kind is OutboxKind.CLOSE_INTERVIEW_ROOM and ack.error is not None:
            # The room could not be deleted: lock it instead, so the applicant cannot keep posting, and tell officers.
            app = self.repo.get_application(int(str(job.payload["application_id"])))
            if app is not None:
                self._note(app, None, f"Could not delete the interview room, so it was locked instead: {ack.error}")
                self._enqueue(OutboxKind.LOCK_INTERVIEW_ROOM, dict(job.payload))
        elif job.kind is OutboxKind.SEND_DM and ack.error is not None:
            # The member could not be DMed (they left, or turned off DMs from server members): kept on the job, where
            # the bank desk shows it beside the answer (docs/bank-desk.md).
            job.payload = {**job.payload, "error": ack.error}
        elif job.kind is OutboxKind.POST_MESSAGE and ack.message_id is not None:
            post = self.repo.get_post(int(str(job.payload["post_id"])))
            if post is not None:
                post.discord_message_id = ack.message_id
                self.repo.save_post(post)
        job.done = True
        self.repo.save_job(job)
        return job

    def post_for_job(self, job: OutboxJob) -> Post | None:
        post_id = job.payload.get("post_id")
        return self.repo.get_post(int(str(post_id))) if post_id is not None else None

    # -------------------------------------------------------------- highlights

    def submit_highlight(self, member_id: int, data: HighlightCreate) -> Highlight:
        ref = parse_clip_url(data.url)
        if ref is None:
            raise Invalid("Clips must be https links to YouTube, a Twitch clip or Streamable")
        waiting = sum(
            1
            for h in self.repo.highlights()
            if h.status is HighlightStatus.SUBMITTED and h.submitted_by_id == member_id
        )
        if waiting >= HIGHLIGHT_QUEUE_CAP:
            raise Conflict(f"You have {HIGHLIGHT_QUEUE_CAP} clips waiting for review already")
        hl = Highlight(
            id=self.repo.next_id(),
            title=data.title,
            provider=ref.provider,
            clip_id=ref.clip_id,
            submitted_by_id=member_id,
            submitted_by=self.name_of(member_id),
            raid_id=data.raid_id,
            boss=data.boss,
            visibility=Visibility.GUILD,
            status=HighlightStatus.SUBMITTED,
            created_at=self.clock(),
        )
        self.repo.save_highlight(hl)
        return hl

    def highlights_to_review(self) -> list[Highlight]:
        return [h for h in self.repo.highlights() if h.status is HighlightStatus.SUBMITTED]

    def review_highlight(self, actor_id: int, hl_id: int, action: HighlightAction) -> Highlight:
        hl = self.repo.get_highlight(hl_id)
        if hl is None:
            raise NotFound("No such highlight")
        if action is HighlightAction.REJECT:
            hl.status = HighlightStatus.REJECTED
        else:
            hl.status = HighlightStatus.PUBLISHED
            hl.visibility = Visibility.PUBLIC if action is HighlightAction.PUBLISH_PUBLIC else Visibility.GUILD
        self.repo.save_highlight(hl)
        self._audit(actor_id, f"highlight.{action.value}", f"highlight:{hl.id}", None)
        return hl

    def highlights_for(self, audience: Audience) -> list[Highlight]:
        shown = [
            h
            for h in self.repo.highlights()
            if h.status is HighlightStatus.PUBLISHED and (h.visibility is Visibility.PUBLIC or audience.signed_in)
        ]
        return sorted(shown, key=lambda h: h.created_at, reverse=True)

    # -------------------------------------------------------------- spotlights

    def create_spotlight(self, actor_id: int, data: SpotlightCreate) -> Spotlight:
        if self.repo.member(data.member_id) is None:
            raise Invalid("Spotlights are about members who have logged in to the hub, so they can consent")
        sp = Spotlight(
            id=self.repo.next_id(),
            member_id=data.member_id,
            member_name=self.name_of(data.member_id),
            character_name=data.character_name,
            class_name=data.class_name,
            headline=data.headline,
            body=data.body,
            written_by_id=actor_id,
            written_by=self.name_of(actor_id),
            consent=SpotlightConsent.PENDING,
            status=SpotlightStatus.DRAFT,
            created_at=self.clock(),
        )
        self.repo.save_spotlight(sp)
        self._audit(actor_id, "spotlight.create", f"spotlight:{sp.id}", None)
        return sp

    def all_spotlights(self) -> list[Spotlight]:
        return self.repo.spotlights()

    def spotlights_about(self, member_id: int) -> list[Spotlight]:
        return [s for s in self.repo.spotlights() if s.member_id == member_id]

    def decide_consent(self, member_id: int, sp_id: int, grant: bool) -> Spotlight:
        sp = self.repo.get_spotlight(sp_id)
        if sp is None or sp.member_id != member_id:
            raise NotFound("No such spotlight")
        sp.consent = SpotlightConsent.GRANTED if grant else SpotlightConsent.DECLINED
        if not grant and sp.status is SpotlightStatus.PUBLISHED:
            sp.status = SpotlightStatus.RETIRED  # withdrawing consent takes it down at once
        self.repo.save_spotlight(sp)
        return sp

    def publish_spotlight(self, actor_id: int, sp_id: int) -> Spotlight:
        sp = self.repo.get_spotlight(sp_id)
        if sp is None:
            raise NotFound("No such spotlight")
        if sp.consent is not SpotlightConsent.GRANTED:
            raise Conflict("A spotlight goes live only after its member agrees to it")
        if sp.status is not SpotlightStatus.DRAFT:
            raise Conflict("Only a draft spotlight can be published")
        sp.status = SpotlightStatus.PUBLISHED
        self.repo.save_spotlight(sp)
        self._audit(actor_id, "spotlight.publish", f"spotlight:{sp.id}", None)
        return sp

    def retire_spotlight(self, actor_id: int, sp_id: int) -> Spotlight:
        sp = self.repo.get_spotlight(sp_id)
        if sp is None:
            raise NotFound("No such spotlight")
        sp.status = SpotlightStatus.RETIRED
        self.repo.save_spotlight(sp)
        self._audit(actor_id, "spotlight.retire", f"spotlight:{sp.id}", None)
        return sp

    def published_spotlights(self) -> list[Spotlight]:
        return [
            s
            for s in self.repo.spotlights()
            if s.status is SpotlightStatus.PUBLISHED and s.consent is SpotlightConsent.GRANTED
        ]

    # ------------------------------------------------------------ recruitment

    def needs(self) -> list[RecruitmentNeed]:
        """Every night's needs as the homepage shows them: in raid-night order, each night's in its officers' order.
        Only what a night's officers can see and change is shown: a row for one configured night, naming a spec or a
        class the comp catalogue knows, once (older guild-wide rows and repeats from two saves at once are left out)."""
        order = list(self.raid_days.day_names) or sorted(self.raid_days.day_ids)
        stored = self.repo.needs()
        shown = []
        for day in order:
            seen: set[str] = set()
            for n in stored:
                key = recruitment.need_id(n.class_name, n.spec, n.secondary_spec)
                if n.raid_days == [day] and key is not None and key not in seen:
                    seen.add(key)
                    shown.append(n)
        return shown

    def night_needs(self, scope: str) -> NightNeeds:
        """What one night is recruiting, as its officers listed it (see `needs` for what is left out)."""
        day = self._night(scope)
        listed = []
        for n in self.needs():
            key = recruitment.need_id(n.class_name, n.spec, n.secondary_spec)
            if n.raid_days != [day] or key is None:
                continue
            second = recruitment.spec_for(n.class_name, n.secondary_spec) if n.secondary_spec else None
            listed.append(
                NightNeed(
                    spec_id=key,
                    class_name=n.class_name,
                    spec=n.spec,
                    role=n.role,
                    priority=n.priority,
                    secondary_spec_id=second.id if second else None,
                    secondary_spec=n.secondary_spec,
                )
            )
        return NightNeeds(raid_day=day, needs=listed)

    def set_night_needs(self, actor_id: int, scope: str, picks: list[NeedPick]) -> NightNeeds:
        """Replace a night's needs with these specs or classes, in this order. An empty list says the night is full."""
        day = self._night(scope)
        if len({p.spec_id for p in picks}) != len(picks):
            raise Invalid("A spec or class is listed twice")
        needs = [self._need(pick, day) for pick in picks]
        self.repo.set_night_needs(day, needs)
        self._audit(actor_id, "recruitment.needs", f"{len(needs)} needs", day)
        return self.night_needs(day)

    @staticmethod
    def _need(pick: NeedPick, day: str) -> RecruitmentNeed:
        """One pick as the need to store: a spec (maybe with a dual spec of the same class) or any spec of a class."""
        if pick.spec_id in CLASSES:
            if pick.secondary_spec_id is not None:
                raise Invalid("A dual-spec recruit needs a primary spec, not just a class")
            return RecruitmentNeed(
                class_name=CLASSES[pick.spec_id],
                spec="",
                role=recruitment.class_role(pick.spec_id),
                priority=pick.priority,
                raid_days=[day],
            )
        spec = SPECS.get(pick.spec_id)
        if spec is None:
            raise Invalid(f"No spec or class has the id {pick.spec_id}")
        second = None
        if pick.secondary_spec_id is not None:
            second = SPECS.get(pick.secondary_spec_id)
            if second is None or second.wow_class != spec.wow_class or second.id == spec.id:
                raise Invalid("A dual spec's second spec must be another spec of the same class")
        return RecruitmentNeed(
            class_name=CLASSES[spec.wow_class],
            spec=spec.name,
            role=recruitment.NEED_ROLES[spec.role],
            priority=pick.priority,
            raid_days=[day],
            secondary_spec=second.name if second else None,
        )

    # ------------------------------------------------------------------ views

    def public_story(self) -> PublicStory:
        return PublicStory(
            guild=self.config.guild,
            realm=self.config.realm,
            tagline=story.TAGLINE,
            story=list(story.STORY),
            discord_invite=self.config.discord_invite,
            progression=self.repo.progression(),
            needs=self.needs(),
            posts=self.feed(PUBLIC_AUDIENCE),
            highlights=self.highlights_for(PUBLIC_AUDIENCE),
            spotlights=self.published_spotlights(),
        )

    def desk(self, scopes: list[str | None]) -> DeskSummary:
        """What waits on an officer across the scopes they lead. [None] is the global tier's whole-guild view."""
        whole_guild = None in scopes
        apps = {a.id for s in scopes for a in self.applications_for(s) if a.status in ACTIVE}
        if whole_guild:
            curate = sum(1 for p in self.repo.posts() if p.status is PostStatus.PENDING_REVIEW)
        else:
            curate = sum(len(self.curation_queue(s)) for s in scopes)
        return DeskSummary(
            applications_waiting=len(apps),
            posts_to_curate=curate,
            highlights_to_review=len(self.highlights_to_review()) if whole_guild else 0,
            spotlights_awaiting_consent=sum(
                1
                for s in self.repo.spotlights()
                if s.status is SpotlightStatus.DRAFT and s.consent is SpotlightConsent.PENDING
            )
            if whole_guild
            else 0,
        )
