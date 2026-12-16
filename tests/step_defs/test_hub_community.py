"""REQ-HUB-STORY, REQ-HUB-RECRUIT, REQ-HUB-DESK, REQ-HUB-POST, REQ-HUB-SPOT: the community layer."""

from __future__ import annotations

import asyncio
import itertools
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from pytest_bdd import given, parsers, scenarios, then, when
from toads_api.community import recruitment
from toads_api.community.clips import parse_clip_url
from toads_api.community.demo import (
    ANNOUNCEMENTS,
    GUILD_POSTS,
    MEMBERS,
    PRINCIPALS,
    SUN_OFFICER_ROLE,
    WED_CHAT,
    demo_service,
)
from toads_api.community.deps import audience_of, officer_scopes
from toads_api.community.repository import InMemoryCommunityRepository, MemberCard
from toads_api.community.schemas import (
    ApplicationCreate,
    ApplicationStatus,
    CurationAction,
    DiscordMessageIn,
    HighlightAction,
    HighlightCreate,
    OutboxAck,
    OutboxKind,
    Post,
    PostCreate,
    PostStatus,
    Role,
    SpotlightCreate,
    Visibility,
)
from toads_api.community.service import CommunityService, Conflict, Forbidden, Invalid, NotFound
from toads_api.rbac import Principal
from toads_bot.cogs.community import NO_PINGS, Community

# ---------------------------------------------------------------- world and shared steps


@dataclass
class World:
    store: CommunityService
    now: datetime = field(default_factory=lambda: datetime(2026, 9, 26, 18, 0, tzinfo=UTC))
    app_id: int = 0
    post: Post | None = None
    last: Any = None

    def who(self, name: str) -> Principal:
        return PRINCIPALS[name]

    def mirror(self, content: str, *, channel: int = ANNOUNCEMENTS, message_id: int = 7001) -> Post:
        post = self.store.ingest_discord_message(
            DiscordMessageIn(
                channel_id=channel, message_id=message_id, author_name="Ribbitz", content=content, created_at=self.now
            )
        )
        assert post is not None
        self.post = post
        return post

    def client(self, who: str) -> TestClient:
        """The real API over this world's service, signed in as a demo principal: for checks the routes own."""
        from conftest import community_client

        return community_client(self.store, PRINCIPALS[who])

    def application(self, day: str, name: str = "Mossbeard") -> ApplicationCreate:
        return ApplicationCreate(
            character_name=name,
            class_name="Shaman",
            spec="Restoration",
            role=Role.HEALER,
            raid_days=[day],
            why_toads="A friend raids here.",
            experience="Cleared SSC elsewhere.",
        )


@pytest.fixture
def world() -> World:
    w = World(store=demo_service(lambda: datetime(2000, 1, 1, tzinfo=UTC)))
    w.store.clock = lambda: w.now
    return w


DAYS = {"Wednesday": "wed", "Sunday": "sun"}


@given("the demo guild")
def demo_guild(world: World) -> None:
    assert world.store.raid_days.day_ids


@given("the demo guild stored in the hub database")
def demo_guild_in_db(world: World) -> None:
    from conftest import sql_community_repository

    clock = world.store.clock
    world.store = demo_service(clock, sql_community_repository())  # type: ignore[arg-type]


@when("the API restarts")
def api_restarts(world: World) -> None:
    from toads_api.community.sql_repository import SqlCommunityRepository

    repo = world.store.repo
    assert isinstance(repo, SqlCommunityRepository)
    # A new service and repository over the same database: nothing carried over in memory.
    world.store = CommunityService(
        repo=SqlCommunityRepository(repo.db),
        config=world.store.config,
        raid_days=world.store.raid_days,
        clock=world.store.clock,
    )


@then("the application is still declined with its full history")
def still_declined(world: World) -> None:
    app = world.store.repo.get_application(world.app_id)
    assert app is not None
    assert app.status is ApplicationStatus.DECLINED
    assert [(e.from_status, e.to_status) for e in app.events] == [
        (None, ApplicationStatus.APPLIED),
        (ApplicationStatus.APPLIED, ApplicationStatus.DECLINED),
    ]
    assert [e.actor_name for e in app.events] == ["Newtonian", "Croakley"]


@given(parsers.parse("the applicant has applied for {day}"))
@when(parsers.parse("the applicant applies for {day}"))
def applicant_applies(world: World, day: str) -> None:
    world.app_id = world.store.apply(PRINCIPALS["applicant"].member_id, world.application(DAYS[day])).id


@when(parsers.parse('the applicant applies for {day} as "{name}"'))
def applicant_applies_as(world: World, day: str, name: str) -> None:
    world.app_id = world.store.apply(PRINCIPALS["applicant"].member_id, world.application(DAYS[day], name)).id


@then(parsers.parse('the application is recorded for "{name}"'))
def recorded_for(world: World, name: str) -> None:
    assert world.store.repo.get_application(world.app_id).character_name == name


@then(parsers.parse('the names "{a}", "{b}" and "{c}" are refused'))
def names_refused(world: World, a: str, b: str, c: str) -> None:
    for name in (a, b, c):
        with pytest.raises(ValidationError):
            world.application("wed", name)


@given("a Wednesday Discord message is waiting for review")
def wed_message(world: World) -> None:
    world.mirror("Wednesday: bring flasks", channel=WED_CHAT, message_id=7200)


@given("a mirrored announcement published as public")
def published_public(world: World) -> None:
    post = world.mirror("We're recruiting healers")
    world.store.curate(world.who("global officer").member_id, None, post.id, CurationAction.PUBLISH, Visibility.PUBLIC)


@when("the Wednesday officer declines the application")
def wed_declines(world: World) -> None:
    world.store.transition(
        world.who("Wednesday officer").member_id, "wed", world.app_id, ApplicationStatus.DECLINED, ""
    )


@when("the applicant withdraws the application")
def applicant_withdraws(world: World) -> None:
    world.store.withdraw(PRINCIPALS["applicant"].member_id, world.app_id)


def advance(world: World, days: int) -> None:
    world.now += timedelta(days=days)


FEATURES = Path(__file__).resolve().parents[1] / "features"
for name in ("hub_story", "hub_recruit", "hub_desk", "hub_post", "hub_spot"):
    scenarios(str(FEATURES / f"{name}.feature"))


def jobs(world: World, kind: OutboxKind) -> list[dict[str, object]]:
    return [j.payload for j in world.store.pending_jobs() if j.kind is kind]


# --------------------------------------------------------------------- story


@given("a public post, a guild post, a public highlight and a published spotlight")
def published_things(world: World) -> None:
    gm, s = world.who("global officer").member_id, world.store
    s.create_post(gm, None, PostCreate(title="Hello world", body="We raid twice a week", visibility=Visibility.PUBLIC))
    s.create_post(gm, None, PostCreate(title="Inside news", body="Loot rules", visibility=Visibility.GUILD))
    hl = s.submit_highlight(4, HighlightCreate(title="Vashj kill", url="https://youtu.be/dQw4w9WgXcQ"))
    s.review_highlight(gm, hl.id, HighlightAction.PUBLISH_PUBLIC)
    sp = s.create_spotlight(
        gm, SpotlightCreate(member_id=4, character_name="Hopscotch", class_name="Rogue", headline="Kicks", body="Lots")
    )
    s.decide_consent(4, sp.id, grant=True)
    s.publish_spotlight(gm, sp.id)


@given("a Discord post waiting for review, a submitted highlight and a spotlight awaiting consent")
def unpublished_things(world: World) -> None:
    gm, s = world.who("global officer").member_id, world.store
    world.mirror("Raid at 19:00")
    s.submit_highlight(4, HighlightCreate(title="Wipe", url="https://streamable.com/abc123"))
    s.create_spotlight(
        gm, SpotlightCreate(member_id=4, character_name="Hopscotch", class_name="Rogue", headline="Kicks", body="Lots")
    )


@when("a visitor opens the public story", target_fixture="story")
def open_story(world: World) -> object:
    return world.store.public_story()


@then("they see the progression and the recruitment needs")
def sees_progress(story: SimpleNamespace) -> None:
    assert story.progression and story.needs


@then("they see the public post, the public highlight and the spotlight")
def sees_public(story: SimpleNamespace) -> None:
    assert [p.title for p in story.posts] == ["Hello world"]
    assert [h.title for h in story.highlights] == ["Vashj kill"]
    assert [s.headline for s in story.spotlights] == ["Kicks"]


@then("they see nothing that was published only to the guild")
def sees_no_guild(story: SimpleNamespace) -> None:
    assert all(p.visibility is Visibility.PUBLIC for p in story.posts)


@then("the story has no posts, highlights or spotlights")
def story_empty(story: SimpleNamespace) -> None:
    assert (story.posts, story.highlights, story.spotlights) == ([], [], [])


# --------------------------------------------------------------- recruitment


@then("the Wednesday officer and the global officer see the application")
def wed_and_gm_see(world: World) -> None:
    assert [a.id for a in world.store.applications_for("wed")] == [world.app_id]
    assert [a.id for a in world.store.applications_for(None)] == [world.app_id]


@then("the Sunday officer does not")
def sun_does_not(world: World) -> None:
    assert world.store.applications_for("sun") == []
    with pytest.raises(NotFound):
        world.store.transition(
            world.who("Sunday officer").member_id, "sun", world.app_id, ApplicationStatus.DECLINED, ""
        )


@given("the Wednesday officer has opened an interview room")
@when("the Wednesday officer opens an interview room")
def open_room(world: World) -> None:
    world.store.open_interview_room(world.who("Wednesday officer").member_id, "wed", world.app_id)
    [job] = [j for j in world.store.pending_jobs() if j.kind is OutboxKind.CREATE_INTERVIEW_ROOM]
    world.store.ack(job.id, OutboxAck(channel_id=6001))


@then("the application is being interviewed")
def interviewing(world: World) -> None:
    assert world.store.repo.get_application(world.app_id).status is ApplicationStatus.INTERVIEWING


@then("the bot is asked for a room for the applicant with the Wednesday and global officer roles only")
def room_job(world: World) -> None:
    [job] = [j for j in world.store.repo.jobs() if j.kind is OutboxKind.CREATE_INTERVIEW_ROOM]
    assert job.payload["discord_user_id"] == 10_005
    assert job.payload["officer_role_ids"] == [12, 900]
    assert SUN_OFFICER_ROLE not in job.payload["officer_role_ids"]  # type: ignore[operator]


def _bot(**kw: object) -> Community:
    return Community(MagicMock(), AsyncMock(), guild_id=1, mirror_channel_ids=set(), post_to_channels=True, **kw)  # type: ignore[arg-type]


@then("the bot creates a channel hidden from everyone else")
def bot_creates(world: World) -> None:
    [job] = [j for j in world.store.repo.jobs() if j.kind is OutboxKind.CREATE_INTERVIEW_ROOM]
    guild = MagicMock()
    guild.default_role = discord.Object(id=1)
    guild.me = MagicMock(id=99, guild_permissions=discord.Permissions.all())
    guild.get_member.return_value = MagicMock(id=10_005, mention="<@10005>")
    guild.get_role.side_effect = lambda rid: discord.Object(id=rid)
    guild.get_channel.return_value = None
    created = MagicMock(id=6001)
    created.send = AsyncMock()
    guild.create_text_channel = AsyncMock(return_value=created)
    asyncio.run(_bot().open_interview_room(guild, dict(job.payload)))
    overwrites = guild.create_text_channel.await_args.kwargs["overwrites"]
    assert {k.id: v.view_channel for k, v in overwrites.items()} == {
        1: False,
        10_005: True,
        12: True,
        900: True,
        99: True,
    }


@then("the bot is asked to lock the interview room")
def lock_job(world: World) -> None:
    [payload] = jobs(world, OutboxKind.LOCK_INTERVIEW_ROOM)
    assert payload["channel_id"] == 6001


@then("the bot leaves the applicant able to read but not post")
def bot_locks(world: World) -> None:
    [payload] = jobs(world, OutboxKind.LOCK_INTERVIEW_ROOM)
    channel = MagicMock(spec=discord.TextChannel)
    applicant, officers = discord.Object(id=10_005), discord.Object(id=12)
    channel.overwrites = {applicant: discord.PermissionOverwrite(send_messages=True), officers: "kept"}
    channel.edit = AsyncMock()
    guild = MagicMock()
    guild.get_channel.return_value = channel
    asyncio.run(_bot().lock_interview_room(guild, dict(payload)))
    new = channel.edit.await_args.kwargs["overwrites"]
    assert (new[applicant].view_channel, new[applicant].send_messages) == (True, False)
    assert new[officers] == "kept"


@then("offering a trial straight from applied is refused with 409")
def trial_refused(world: World) -> None:
    with pytest.raises(Conflict) as e:
        world.store.transition(
            world.who("Wednesday officer").member_id, "wed", world.app_id, ApplicationStatus.TRIAL_OFFERED, ""
        )
    assert e.value.status_code == 409


@then("every pair of statuses outside the pipeline is refused")
def pipeline_closed(world: World) -> None:
    allowed = {
        (ApplicationStatus.APPLIED, ApplicationStatus.INTERVIEWING),
        (ApplicationStatus.APPLIED, ApplicationStatus.ACCEPTED),
        (ApplicationStatus.APPLIED, ApplicationStatus.DECLINED),
        (ApplicationStatus.APPLIED, ApplicationStatus.WITHDRAWN),
        (ApplicationStatus.INTERVIEWING, ApplicationStatus.TRIAL_OFFERED),
        (ApplicationStatus.INTERVIEWING, ApplicationStatus.ACCEPTED),
        (ApplicationStatus.INTERVIEWING, ApplicationStatus.DECLINED),
        (ApplicationStatus.INTERVIEWING, ApplicationStatus.WITHDRAWN),
        (ApplicationStatus.TRIAL_OFFERED, ApplicationStatus.ACCEPTED),
        (ApplicationStatus.TRIAL_OFFERED, ApplicationStatus.DECLINED),
        (ApplicationStatus.TRIAL_OFFERED, ApplicationStatus.WITHDRAWN),
    }
    for a, b in itertools.product(ApplicationStatus, repeat=2):
        assert recruitment.can_transition(a, b) is ((a, b) in allowed)


@then("a second application is refused with 409")
def second_refused(world: World) -> None:
    with pytest.raises(Conflict):
        world.store.apply(5, world.application("wed"))


@then("a new application 29 days later is refused with 409")
def day_29(world: World) -> None:
    advance(world, 29)
    with pytest.raises(Conflict):
        world.store.apply(5, world.application("wed"))


@then("a new application 31 days later is accepted")
def day_31(world: World) -> None:
    world.now += timedelta(days=2)
    assert world.store.apply(5, world.application("wed")).status is ApplicationStatus.APPLIED


@then(
    "the application asks for character, class, primary role, secondary role and why Toads, with spec, dual spec, "
    "raid days, "
    "experience, availability and a Warcraft Logs link as optional extras"
)
def form_fields() -> None:
    fields = ApplicationCreate.model_fields
    required = {"character_name", "class_name", "role", "why_toads"}
    optional = {"secondary_role", "spec", "secondary_spec", "raid_days", "experience", "availability", "logs_url"}
    assert set(fields) == required | optional
    assert {name for name, f in fields.items() if f.is_required()} == required


@given(parsers.parse("the demo guild with interviewers {first} and {second}"))
def demo_guild_with_interviewers(world: World, first: str, second: str) -> None:
    world.store.config = world.store.config.model_copy(update={"interviewers": [first, second]})


@then(parsers.parse("the bot is asked for a room for the applicant with {first} and {second} and no officer roles"))
def room_job_for_interviewers(world: World, first: str, second: str) -> None:
    [job] = [j for j in world.store.repo.jobs() if j.kind is OutboxKind.CREATE_INTERVIEW_ROOM]
    assert job.payload["discord_user_id"] == 10_005
    assert job.payload["interviewers"] == [first, second]
    assert job.payload["officer_role_ids"] == []


@then("the bot creates the room for the applicant and the two interviewers with the answers in it")
def bot_creates_for_interviewers(world: World) -> None:
    [job] = [j for j in world.store.repo.jobs() if j.kind is OutboxKind.CREATE_INTERVIEW_ROOM]
    people = []
    for i, name in enumerate(job.payload["interviewers"] or []):  # type: ignore[union-attr]
        person = MagicMock(id=501 + i, mention=f"<@{501 + i}>")
        person.name = name
        people.append(person)
    guild = MagicMock()
    guild.default_role = discord.Object(id=1)
    guild.me = MagicMock(id=99, guild_permissions=discord.Permissions.all())
    guild.members = people
    guild.get_member.return_value = MagicMock(id=10_005, mention="<@10005>")
    guild.get_channel.return_value = None
    created = MagicMock(id=6001)
    created.send = AsyncMock()
    guild.create_text_channel = AsyncMock(return_value=created)
    asyncio.run(_bot().open_interview_room(guild, dict(job.payload)))
    overwrites = guild.create_text_channel.await_args.kwargs["overwrites"]
    assert {k.id: v.view_channel for k, v in overwrites.items()} == {
        1: False,
        10_005: True,
        501: True,
        502: True,
        99: True,
    }
    embed = created.send.await_args.kwargs["embed"]
    assert {f.name: f.value for f in embed.fields}["Why Toads?"] == "A friend raids here."


def _room_job(world: World) -> Any:
    return next(j for j in world.store.pending_jobs() if j.kind is OutboxKind.CREATE_INTERVIEW_ROOM)


def _mine(world: World) -> dict[str, Any]:
    [app] = world.client("applicant").get("/api/applications/mine").json()
    assert app["id"] == world.app_id
    return dict(app)


@when("the bot reports that it needs Manage Roles to open the room")
def bot_gives_up(world: World) -> None:
    world.store.ack(_room_job(world).id, OutboxAck(error="The Toad Bot needs Manage Roles in the server"))


@then("the applicant's application says the room could not open because the bot needs Manage Roles")
def room_error_shown(world: World) -> None:
    mine = _mine(world)
    assert mine["interview_room_error"] == "The Toad Bot needs Manage Roles in the server"
    assert mine["interview_room_url"] is None
    [seen] = world.store.applications_for("wed")
    assert seen.interview_room_error == mine["interview_room_error"]
    assert world.store.pending_jobs() == []  # given up, not retried forever


@then("the Wednesday officer can ask for the room again, which clears the reason")
def room_asked_again(world: World) -> None:
    world.store.open_interview_room(world.who("Wednesday officer").member_id, "wed", world.app_id)
    assert world.store.repo.get_application(world.app_id).interview_room_error is None
    world.store.ack(_room_job(world).id, OutboxAck(channel_id=6002))
    assert world.store.repo.get_application(world.app_id).interview_channel_id == 6002


@then("the applicant's application has no room link")
def no_room_link(world: World) -> None:
    assert _mine(world)["interview_room_url"] is None


@when("the bot reports the room it opened")
def bot_opened(world: World) -> None:
    world.store.ack(_room_job(world).id, OutboxAck(channel_id=6001))


@then("the applicant's application links to that room in the Toads Discord")
def room_link(world: World) -> None:
    from conftest import GUILD_ID

    assert _mine(world)["interview_room_url"] == f"https://discord.com/channels/{GUILD_ID}/6001"


@when("an applicant who has left the Toads Discord sends an application")
def applies_after_leaving(world: World) -> None:
    from conftest import community_client

    client = community_client(world.store, PRINCIPALS["applicant"], left_discord=frozenset({10_005}))
    world.last = client.post("/api/applications", json=world.application("wed").model_dump())


@then("the application is refused with 403 asking them to join the Discord")
def refused_not_in_discord(world: World) -> None:
    assert world.last.status_code == 403
    assert "Toads Discord" in world.last.json()["detail"]


@then("no application or interview room is recorded")
def nothing_recorded(world: World) -> None:
    assert world.store.repo.applications() == []
    assert world.store.repo.jobs() == []


def discord_id_made(at: datetime) -> int:
    """A Discord snowflake for an account created at this moment."""
    return (int(at.timestamp() * 1000) - recruitment.DISCORD_EPOCH_MS) << 22


@when(parsers.parse("an applicant whose Discord account is {days:d} days old applies for {day}"))
def new_account_applies(world: World, days: int, day: str) -> None:
    repo = world.store.repo
    assert isinstance(repo, InMemoryCommunityRepository)
    repo.members[5] = MemberCard("Newtonian", discord_id_made(world.now - timedelta(days=days)))
    with pytest.raises(Conflict) as refused:
        world.store.apply(5, world.application(DAYS[day]))
    world.last = refused.value


@then("the application is refused with 409 naming the day they can apply")
def refused_new_account(world: World) -> None:
    assert world.last.status_code == 409
    assert "01 October" in str(world.last)


@then("the same applicant is accepted once the account is 7 days old")
def accepted_when_old_enough(world: World) -> None:
    advance(world, 5)
    assert world.store.apply(5, world.application("wed")).status is ApplicationStatus.APPLIED


@given("the applicant has applied and withdrawn 3 times today")
def apply_withdraw_loop(world: World) -> None:
    for _ in range(3):
        app = world.store.apply(5, world.application("wed"))
        world.store.withdraw(5, app.id)
        world.now += timedelta(minutes=5)


@then("a fourth application is refused with 409")
def fourth_refused(world: World) -> None:
    with pytest.raises(Conflict, match="this week"):
        world.store.apply(5, world.application("wed"))


@then("an application 8 days later is accepted")
def day_8(world: World) -> None:
    advance(world, 8)
    assert world.store.apply(5, world.application("wed")).status is ApplicationStatus.APPLIED


@then("a Warcraft Logs link must be an https link to warcraftlogs.com")
def logs_link() -> None:
    assert recruitment.valid_logs_url("https://fresh.warcraftlogs.com/character/eu/spineshatter/x")
    assert recruitment.valid_logs_url("https://forever.warcraftlogs.com/character/eu/spineshatter/x")
    assert not recruitment.valid_logs_url("http://fresh.warcraftlogs.com/character/eu/spineshatter/x")
    assert not recruitment.valid_logs_url("https://warcraftlogs.com.evil.example/x")


# ---------------------------------------------------------------------- desk


@then("the Wednesday officer's desk shows no applications and one post to curate")
def wed_desk(world: World) -> None:
    desk = world.store.desk(officer_scopes(world.who("Wednesday officer")))
    assert (desk.applications_waiting, desk.posts_to_curate) == (0, 1)


@then("the Sunday officer's desk shows one application")
def sun_desk(world: World) -> None:
    desk = world.store.desk(officer_scopes(world.who("Sunday officer")))
    assert (desk.applications_waiting, desk.posts_to_curate) == (1, 0)


# --------------------------------------------------------------------- posts


@when("the bot mirrors an announcement")
def mirrors(world: World) -> None:
    world.mirror("Raid moved to 19:00")


@then("members do not see it")
def members_do_not_see(world: World) -> None:
    assert world.store.feed(audience_of(world.who("Wednesday raider"))) == []


@when("the global officer publishes it to the guild")
def gm_publishes(world: World) -> None:
    if world.post is not None:
        world.store.curate(
            world.who("global officer").member_id, None, world.post.id, CurationAction.PUBLISH, Visibility.GUILD
        )
    else:
        [hl] = world.store.repo.highlights()
        world.store.review_highlight(world.who("global officer").member_id, hl.id, HighlightAction.PUBLISH_GUILD)


@then("members see it marked as from Discord")
def members_see(world: World) -> None:
    [post] = world.store.feed(audience_of(world.who("Sunday trial")))
    assert post.origin.value == "discord"


@when("the global officer writes a post and ticks also post to Discord")
def gm_writes(world: World) -> None:
    world.post = world.store.create_post(
        world.who("global officer").member_id,
        None,
        PostCreate(title="Patch day", body="No raid", publish_to_discord=True),
    )


@then("the bot is asked to post it to the guild posts channel")
def post_job(world: World) -> None:
    assert jobs(world, OutboxKind.POST_MESSAGE) == [{"post_id": world.post.id, "channel_id": GUILD_POSTS}]  # type: ignore[union-attr]


@when("the bot reports the Discord message it sent")
def bot_acks(world: World) -> None:
    [job] = [j for j in world.store.pending_jobs() if j.kind is OutboxKind.POST_MESSAGE]
    world.store.ack(job.id, OutboxAck(message_id=8001))


@when("the global officer edits the post")
def gm_edits(world: World) -> None:
    assert world.post is not None
    world.store.update_post(
        world.who("global officer").member_id, None, world.post.id, PostCreate(title="Patch day", body="Thu")
    )


@then("the bot is asked to edit that Discord message")
def edit_job(world: World) -> None:
    [payload] = jobs(world, OutboxKind.EDIT_MESSAGE)
    assert payload["message_id"] == 8001


@when("its author edits it in Discord")
def author_edits(world: World) -> None:
    world.mirror("Actually, something else entirely")


@then("it is waiting for review again and flagged as edited")
def back_to_review(world: World) -> None:
    assert world.post is not None
    assert (world.post.status, world.post.edited_since_review) == (PostStatus.PENDING_REVIEW, True)


@then("the public story does not show it")
def not_on_story(world: World) -> None:
    story = world.store.public_story()
    assert story.posts == [] and story.spotlights == []


@when("its author deletes it in Discord")
def author_deletes(world: World) -> None:
    assert world.post is not None and world.post.discord_message_id is not None
    world.store.discord_message_deleted(world.post.discord_message_id)


@then("nobody sees it on the hub")
def nobody_sees(world: World) -> None:
    assert world.store.feed(audience_of(world.who("global officer"))) == []
    assert world.store.public_story().posts == []


@when('the bot mirrors "@everyone raid in 5 @here"')
def mirrors_ping(world: World) -> None:
    world.mirror("@everyone raid in 5 @here")


@then("the stored post cannot ping anyone")
def no_ping_stored(world: World) -> None:
    assert world.post is not None
    assert "@everyone" not in world.post.body and "@here" not in world.post.body


@then("the bot sends officer posts with every mention type switched off")
def no_ping_sent() -> None:
    assert (NO_PINGS.everyone, NO_PINGS.users, NO_PINGS.roles, NO_PINGS.replied_user) == (False, False, False, False)


@then("the Wednesday officer cannot publish it as public")
def wed_not_public(world: World) -> None:
    assert world.post is not None
    # A tier check, so it is the route layer's to refuse: go through the real API.
    r = world.client("Wednesday officer").post(
        f"/api/days/wed/admin/curation/{world.post.id}", json={"action": "publish", "visibility": "public"}
    )
    assert r.status_code == 403
    assert world.post.status is PostStatus.PENDING_REVIEW


@then("the Sunday officer cannot see or curate it")
def sun_cannot(world: World) -> None:
    assert world.post is not None
    assert world.store.curation_queue("sun") == []
    with pytest.raises(NotFound):
        world.store.curate(world.who("Sunday officer").member_id, "sun", world.post.id, CurationAction.PUBLISH, None)


@then("a message from an unlisted channel is refused")
def unlisted(world: World) -> None:
    with pytest.raises(Forbidden):
        world.mirror("officer chat", channel=987654)


# ---------------------------------------------------------------- highlights


@then("a YouTube, a Twitch and a Streamable link are accepted as provider and clip id")
def clips_ok() -> None:
    for url, provider, clip in [
        ("https://youtu.be/dQw4w9WgXcQ", "youtube", "dQw4w9WgXcQ"),
        ("https://clips.twitch.tv/BraveTinyToad", "twitch", "BraveTinyToad"),
        ("https://streamable.com/abc123", "streamable", "abc123"),
    ]:
        ref = parse_clip_url(url)
        assert ref is not None and (ref.provider.value, ref.clip_id) == (provider, clip)


@then("a link to any other host, or over http, is refused")
def clips_refused() -> None:
    for url in ("https://evil.example/watch?v=dQw4w9WgXcQ", "http://youtu.be/dQw4w9WgXcQ", "javascript:alert(1)"):
        assert parse_clip_url(url) is None


@when("the raider submits a clip")
def raider_submits(world: World) -> None:
    world.store.submit_highlight(4, HighlightCreate(title="Vashj", url="https://youtu.be/dQw4w9WgXcQ"))


@then("nobody sees it yet")
def nobody_sees_clip(world: World) -> None:
    assert world.store.highlights_for(audience_of(world.who("global officer"))) == []


@then("members see it and the public story does not")
def members_see_clip(world: World) -> None:
    assert len(world.store.highlights_for(audience_of(world.who("Sunday trial")))) == 1
    assert world.store.public_story().highlights == []


@when("the global officer writes a spotlight about the raider")
def gm_spotlight(world: World) -> None:
    world.last = world.store.create_spotlight(
        world.who("global officer").member_id,
        SpotlightCreate(member_id=4, character_name="Hopscotch", class_name="Rogue", headline="Kicks", body="Lots"),
    )


@then("publishing it is refused with 409")
def spotlight_refused(world: World) -> None:
    with pytest.raises(Conflict):
        world.store.publish_spotlight(world.who("global officer").member_id, world.last.id)


@when("the raider agrees to it")
def raider_agrees(world: World) -> None:
    world.store.decide_consent(4, world.last.id, grant=True)


@when("the global officer publishes it")
def gm_publishes_spotlight(world: World) -> None:
    world.store.publish_spotlight(world.who("global officer").member_id, world.last.id)


@then("the public story shows it")
def story_shows(world: World) -> None:
    assert [s.headline for s in world.store.public_story().spotlights] == ["Kicks"]


@when("the raider withdraws agreement")
def raider_withdraws(world: World) -> None:
    world.store.decide_consent(4, world.last.id, grant=False)


# ------------------------------------------------------ sign-in return path


def _sign_in(world: World, next_page: str) -> None:
    from urllib.parse import urlencode

    from conftest import Hub

    hub = Hub()
    with hub.client:  # the lifespan builds the app's services
        login = hub.client.get(f"/auth/login?{urlencode({'next': next_page})}", follow_redirects=False)
        world.last = hub.callback(hub.authorize(login, hub.user(nick="Newt")))


@when("a Toads Discord member signs in from the recruit page")
def signs_in_from_recruit(world: World) -> None:
    _sign_in(world, "recruit")


@then("they land back on the recruit page")
def back_on_recruit(world: World) -> None:
    from conftest import HUB

    assert world.last.headers["location"] == f"{HUB}/recruit"


@then("a sign-in that asks to return to another site lands on the hub home")
def other_site_lands_on_hub(world: World) -> None:
    from conftest import HUB

    _sign_in(world, "https://evil.example/")
    assert world.last.headers["location"] == f"{HUB}/hub"


# ------------------------------------------------------------- interview panels


def _discord_id(username: str) -> int:
    return next(card.discord_user_id for card in MEMBERS.values() if card.display_name.lower() == username)


def _put_on_panel(world: World, who: str, username: str, day: str) -> Any:
    body = {"discord_user_id": str(_discord_id(username))}
    return world.client(who).post(f"/api/days/{DAYS[day]}/admin/interview-panel", json=body)


@given(parsers.parse("the Sunday officer has put {first} and {second} from the Discord on the Sunday interview panel"))
def sunday_panel(world: World, first: str, second: str) -> None:
    for username in (first, second):
        found = world.client("Sunday officer").get("/api/days/sun/admin/discord-members", params={"q": username[:4]})
        assert username in [m["username"] for m in found.json()]
        assert _put_on_panel(world, "Sunday officer", username, "Sunday").status_code == 201


@then(
    parsers.parse(
        "the bot is asked for a room for the applicant with {first} and {second} by Discord id and no officer roles"
    )
)
def room_job_for_panel(world: World, first: str, second: str) -> None:
    [job] = [j for j in world.store.repo.jobs() if j.kind is OutboxKind.CREATE_INTERVIEW_ROOM]
    assert job.payload["interviewers"] == [str(_discord_id(first)), str(_discord_id(second))]
    assert job.payload["officer_role_ids"] == []


@then(parsers.parse("a Wednesday applicant still gets {first} and {second}"))
def wednesday_falls_back(world: World, first: str, second: str) -> None:
    assert world.store.interviewers_for(["wed"]) == [first, second]


@when(parsers.parse("the Wednesday officer tries to put {username} on the Sunday interview panel"))
def wed_officer_tries(world: World, username: str) -> None:
    world.last = _put_on_panel(world, "Wednesday officer", username, "Sunday")


@then("the hub refuses it with 403")
def refused_403(world: World) -> None:
    assert world.last.status_code == 403
    assert world.store.repo.interview_panel("sun") == []


@then(parsers.parse("the global officer can put {username} on the Sunday interview panel"))
def global_officer_puts(world: World, username: str) -> None:
    r = _put_on_panel(world, "global officer", username, "Sunday")
    assert r.status_code == 201
    assert [i["username"] for i in r.json()["interviewers"]] == [username]


@then("the audit log names the Sunday panel change")
def panel_audited(world: World) -> None:
    assert [(a.action, a.raid_day) for a in world.store.repo.audit()] == [("recruitment.panel_add", "sun")]


# ---------------------------------------------------------------- decisions panel


@given("the demo guild with Wednesday raider role 41 and role 42 tied to the Wednesday Toad badge")
def demo_guild_with_raider_roles(world: World) -> None:
    from dataclasses import replace

    world.store.raid_days = replace(
        world.store.raid_days, raider_roles={"wed": (41,)}, badge_raider_roles=lambda: {"wed": {42}}
    )


@when(parsers.parse('the {who} notes "{body}"'))
def officer_notes(world: World, who: str, body: str) -> None:
    world.now += timedelta(minutes=1)
    world.store.add_note(world.who(who).member_id, "wed", world.app_id, body)


@then("the Wednesday Decisions panel lists the application with both notes, oldest first")
def panel_with_notes(world: World) -> None:
    r = world.client("Wednesday officer").get("/api/days/wed/admin/decisions")
    assert r.status_code == 200
    [card] = r.json()["waiting"]
    assert card["application"]["id"] == world.app_id
    assert [(n["author_name"], n["body"]) for n in card["notes"]] == [
        ("Croakley", "Strong healer, logs look good"),
        ("Ribbitz", "Free on Wednesdays"),
    ]
    assert [a.action for a in world.store.repo.audit()] == ["application.note", "application.note"]


@then("the Sunday officer can neither see the application on the Sunday panel nor note it")
def sunday_cannot(world: World) -> None:
    sunday = world.client("Sunday officer")
    assert sunday.get("/api/days/sun/admin/decisions").json()["waiting"] == []
    assert sunday.get("/api/days/wed/admin/decisions").status_code == 403
    note = {"body": "Sneaky"}
    assert sunday.post(f"/api/days/sun/admin/applications/{world.app_id}/notes", json=note).status_code == 404
    assert sunday.post(f"/api/days/wed/admin/applications/{world.app_id}/notes", json=note).status_code == 403


@given("the applicant has sent an application that names no night")
def applicant_applies_for_no_night(world: World) -> None:
    app = world.application("wed").model_copy(update={"raid_days": []})
    world.app_id = world.store.apply(PRINCIPALS["applicant"].member_id, app).id


@then("no night's officers can see or note the application")
def no_night_sees(world: World) -> None:
    for officer, day in (("Wednesday officer", "wed"), ("Sunday officer", "sun")):
        client = world.client(officer)
        assert client.get(f"/api/days/{day}/admin/applications").json() == []
        assert client.get(f"/api/days/{day}/admin/decisions").json()["waiting"] == []
        note = {"body": "Mine?"}
        assert client.post(f"/api/days/{day}/admin/applications/{world.app_id}/notes", json=note).status_code == 404


@then("the global officer sees the application")
def global_sees(world: World) -> None:
    assert [a["id"] for a in world.client("global officer").get("/api/admin/applications").json()] == [world.app_id]


@when("the global officer opens an interview room")
def global_opens_room(world: World) -> None:
    r = world.client("global officer").post(f"/api/admin/applications/{world.app_id}/interview-room")
    assert r.status_code == 202, r.text


@then("the bot is asked for a room for the applicant with the global officer role only")
def global_room_job(world: World) -> None:
    from toads_api.community.demo import GLOBAL_ROLE

    [job] = [j for j in world.store.repo.jobs() if j.kind is OutboxKind.CREATE_INTERVIEW_ROOM]
    assert job.payload["officer_role_ids"] == [GLOBAL_ROLE]


@then("the applicant's own view of the application carries no notes")
def applicant_sees_no_notes(world: World) -> None:
    [mine] = world.client("applicant").get("/api/applications/mine").json()
    assert "notes" not in mine
    assert "Strong healer" not in str(mine)


def _decide(world: World, decision: str) -> Any:
    world.now += timedelta(minutes=5)
    return world.client("Wednesday officer").post(
        f"/api/days/wed/admin/applications/{world.app_id}/decision", json={"decision": decision}
    )


@when("the Wednesday officer rejects the application on the Decisions panel")
def officer_rejects(world: World) -> None:
    assert _decide(world, "reject").status_code == 200


@when("the Wednesday officer accepts the application on the Decisions panel")
def officer_accepts(world: World) -> None:
    assert _decide(world, "accept").status_code == 200


@then("the application is declined and listed as decided, not waiting")
def declined_and_decided(world: World) -> None:
    board = world.store.decisions("wed")
    assert board.waiting == []
    [card] = board.decided
    assert card.application.status is ApplicationStatus.DECLINED
    assert card.decided_at == world.now


@then("the bot is asked to delete the interview room")
def close_job(world: World) -> None:
    [payload] = jobs(world, OutboxKind.CLOSE_INTERVIEW_ROOM)
    assert payload["channel_id"] == 6001
    assert jobs(world, OutboxKind.LOCK_INTERVIEW_ROOM) == []


@then("the bot deletes the channel")
def bot_deletes(world: World) -> None:
    [payload] = jobs(world, OutboxKind.CLOSE_INTERVIEW_ROOM)
    channel = MagicMock(spec=discord.TextChannel)
    channel.delete = AsyncMock()
    guild = MagicMock()
    guild.get_channel.return_value = channel
    asyncio.run(_bot().close_interview_room(guild, dict(payload)))
    channel.delete.assert_awaited_once()


@then("a second decision on it is refused with 409")
def decided_twice(world: World) -> None:
    assert _decide(world, "accept").status_code == 409


@then("the application is accepted for Wednesday")
def accepted_for_wednesday(world: World) -> None:
    app = world.store.repo.get_application(world.app_id)
    assert app is not None
    assert app.status is ApplicationStatus.ACCEPTED
    assert app.events[-1].note == "Accepted for Wednesday"
    assert [j.kind for j in world.store.pending_jobs()] == [
        OutboxKind.LOCK_INTERVIEW_ROOM,
        OutboxKind.WELCOME_RECRUIT,
    ]


@then("the bot is asked to give the applicant roles 41 and 42 and welcome them in the interview room")
def welcome_job(world: World) -> None:
    [payload] = jobs(world, OutboxKind.WELCOME_RECRUIT)
    assert payload["discord_user_id"] == 10_005
    assert payload["role_ids"] == [41, 42]
    assert payload["channel_id"] == 6001
    assert payload["night"] == "Wednesday"


@then("the bot gives the roles and posts the welcome")
def bot_welcomes(world: World) -> None:
    [payload] = jobs(world, OutboxKind.WELCOME_RECRUIT)
    member = MagicMock(id=10_005, mention="<@10005>")
    member.add_roles = AsyncMock()
    channel = MagicMock(spec=discord.TextChannel)
    channel.send = AsyncMock()
    guild = MagicMock()
    guild.get_member.return_value = member
    guild.get_role.side_effect = lambda rid: discord.Object(id=rid)
    guild.get_channel.return_value = channel
    asyncio.run(_bot().welcome_recruit(guild, dict(payload)))
    assert [r.id for r in member.add_roles.await_args.args] == [41, 42]
    assert "Wednesday" in channel.send.await_args.args[0]


@then("once the bot reports it, the Decisions panel notes that the Toad Bot gave the Wednesday raider role")
def bot_note(world: World) -> None:
    [job] = [j for j in world.store.pending_jobs() if j.kind is OutboxKind.WELCOME_RECRUIT]
    world.store.ack(job.id, OutboxAck())
    [card] = world.store.decisions("wed").decided
    assert [(n.author_name, n.body) for n in card.notes] == [
        (None, "Gave Mossbeard the Wednesday raider role in Discord.")
    ]


@then("the Decisions panel notes that no Discord role is set for Wednesday raiders")
def no_role_note(world: World) -> None:
    [card] = world.store.decisions("wed").decided
    [note] = card.notes
    assert note.author_name is None
    assert note.body.startswith("No Discord role is set for Wednesday raiders, so give Mossbeard theirs by hand.")


@then("the bot is not asked to give any role")
def no_welcome_job(world: World) -> None:
    assert jobs(world, OutboxKind.WELCOME_RECRUIT) == []


# ------------------------------------------------------------------ recruitment needs


@when("the Sunday officer lists Guardian Druid at high priority and Shadow Priest for Sunday")
def sunday_lists_needs(world: World) -> None:
    body = {"needs": [{"spec_id": "druid-guardian", "priority": "high"}, {"spec_id": "priest-shadow"}]}
    assert world.client("Sunday officer").put("/api/days/sun/admin/recruitment-needs", json=body).status_code == 200


def _night_needs(world: World, day: str) -> list[tuple[str, str, str]]:
    return [(n.class_name, n.spec, n.priority.value) for n in world.store.needs() if n.raid_days == [day]]


@then("a visitor sees Guardian Druid and Shadow Priest as Sunday's needs, in that order")
def visitor_sees_sunday(world: World) -> None:
    from conftest import community_client

    public = community_client(world.store).get("/api/public/recruitment").json()
    sunday = [(n["class_name"], n["spec"], n["role"], n["priority"]) for n in public if n["raid_days"] == ["sun"]]
    assert sunday == [("Druid", "Guardian", "Tank", "high"), ("Priest", "Shadow", "Ranged", "medium")]


@then("Wednesday's needs are unchanged")
def wednesday_unchanged(world: World) -> None:
    assert _night_needs(world, "wed") == [("Shaman", "Restoration", "high")]


@then("the change is on the audit log for Sunday")
def needs_audited(world: World) -> None:
    [record] = [r for r in world.store.repo.audit() if r.action == "recruitment.needs"]
    assert (record.raid_day, record.target) == ("sun", "2 needs")


@then("the Wednesday officer cannot set Sunday's recruitment needs")
def wed_cannot_set_sunday(world: World) -> None:
    body = {"needs": [{"spec_id": "mage-fire"}]}
    assert world.client("Wednesday officer").put("/api/days/sun/admin/recruitment-needs", json=body).status_code == 403


@then("a spec the hub does not know, or the same spec twice, is refused for Sunday")
def bad_specs_refused(world: World) -> None:
    officer = world.client("Sunday officer")
    for needs in ([{"spec_id": "druid-moonkin"}], [{"spec_id": "mage-fire"}, {"spec_id": "mage-fire"}]):
        assert officer.put("/api/days/sun/admin/recruitment-needs", json={"needs": needs}).status_code == 422


@then("Sunday's needs are still empty")
def sunday_still_empty(world: World) -> None:
    assert _night_needs(world, "sun") == []


@when("the Sunday officer lists Mage for any spec and Holy Paladin as a dual-spec recruit with Retribution for Sunday")
def sunday_lists_class_and_dual(world: World) -> None:
    body = {"needs": [{"spec_id": "mage"}, {"spec_id": "paladin-holy", "secondary_spec_id": "paladin-retribution"}]}
    assert world.client("Sunday officer").put("/api/days/sun/admin/recruitment-needs", json=body).status_code == 200


@then("a visitor sees Mage with any spec and Holy Paladin with a Retribution dual spec as Sunday's needs")
def visitor_sees_class_and_dual(world: World) -> None:
    from conftest import community_client

    public = community_client(world.store).get("/api/public/recruitment").json()
    sunday = [(n["class_name"], n["spec"], n["role"], n["secondary_spec"]) for n in public if n["raid_days"] == ["sun"]]
    assert sunday == [("Mage", "", "Ranged", None), ("Paladin", "Holy", "Healer", "Retribution")]


@then("a dual spec of another class, or a dual spec for a whole class, is refused for Sunday")
def bad_dual_specs_refused(world: World) -> None:
    officer = world.client("Sunday officer")
    for need in (
        {"spec_id": "paladin-holy", "secondary_spec_id": "priest-holy"},
        {"spec_id": "mage", "secondary_spec_id": "mage-fire"},
    ):
        assert officer.put("/api/days/sun/admin/recruitment-needs", json={"needs": [need]}).status_code == 422
    assert [(n.class_name, n.spec) for n in world.store.needs() if n.raid_days == ["sun"]] == [
        ("Mage", ""),
        ("Paladin", "Holy"),
    ]


@when("the applicant applies as a Restoration Shaman with an Elemental dual spec")
def applicant_applies_with_dual_spec(world: World) -> None:
    app = world.application("wed").model_copy(update={"secondary_spec": "Elemental"})
    world.app_id = world.store.apply(PRINCIPALS["applicant"].member_id, app).id


@then("the application keeps Restoration with an Elemental dual spec")
def application_keeps_specs(world: World) -> None:
    [app] = [a for a in world.store.repo.applications() if a.id == world.app_id]
    assert (app.spec, app.secondary_spec) == ("Restoration", "Elemental")
    world.store.open_interview_room(world.who("Wednesday officer").member_id, "wed", world.app_id)
    [job] = [j for j in world.store.pending_jobs() if j.kind is OutboxKind.CREATE_INTERVIEW_ROOM]
    assert (job.payload["spec"], job.payload["secondary_spec"]) == ("Restoration", "Elemental")


@then("a spec of another class, or a dual spec without a primary spec, is refused")
def bad_applicant_specs_refused(world: World) -> None:
    base = world.application("wed", name="Bogwalker")
    for update in ({"spec": "Fire"}, {"spec": "", "secondary_spec": "Elemental"}):
        with pytest.raises(Invalid):
            world.store.apply(PRINCIPALS["Wednesday raider"].member_id, base.model_copy(update=update))
