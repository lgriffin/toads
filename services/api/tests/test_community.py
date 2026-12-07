"""Community routes: recruitment and interview rooms, two-way posts, highlight reels, spotlights, the bot's routes."""

from __future__ import annotations

import itertools
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from toads_api.community import routes
from toads_api.community.demo import ANNOUNCEMENTS, GUILD_POSTS, PRINCIPALS, WED_CHAT, demo_service
from toads_api.community.schemas import Role
from toads_api.community.service import CommunityService, Invalid
from toads_api.main import create_app
from toads_api.rbac import Permission, Principal, can

from conftest import community_client, sql_community_repository

TOKEN = "test-service-token"  # noqa: S105  (conftest.make_settings)
BOT = {"Authorization": f"Bearer {TOKEN}"}


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 9, 26, 18, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture(params=["memory", "sql"])
def store(request: pytest.FixtureRequest, clock: Clock) -> CommunityService:
    """Every route test runs over both repositories, so Postgres storage keeps the same rules."""
    return demo_service(clock, sql_community_repository() if request.param == "sql" else None)  # type: ignore[arg-type]


@pytest.fixture
def as_(store: CommunityService) -> Iterator[Any]:
    """as_("Wednesday officer") -> a TestClient signed in as that demo principal; as_(None) is anonymous."""

    def make(who: str | Principal | None) -> TestClient:
        return community_client(store, PRINCIPALS[who] if isinstance(who, str) else who)

    yield make


def _discord_msg(channel: int, message: int, content: str) -> dict[str, Any]:
    return {
        "channel_id": channel,
        "message_id": message,
        "author_name": "Ribbitz",
        "content": content,
        "created_at": "2026-09-26T17:00:00Z",
    }


APPLICATION = {
    "character_name": "Mossbeard",
    "class_name": "Shaman",
    "spec": "Restoration",
    "role": "Healer",
    "secondary_role": "Ranged",
    "why_toads": "A friend raids with you and says the pond is a good place to be.",
    "raid_days": ["wed"],
    "experience": "Cleared SSC on another server; happy to trial.",
    "availability": "Wednesdays and most Sundays",
    "logs_url": "https://fresh.warcraftlogs.com/character/eu/spineshatter/mossbeard",
}


# --------------------------------------------------------------- RBAC matrix

# Every community route with the permission it needs. A new route without a row here fails
# test_every_community_route_is_in_the_matrix, so no route ships without a permission (REQ-HUB-DAY-021).
ROUTES: list[tuple[str, str, Permission]] = (
    [
        ("GET", "/api/posts", Permission.VIEW_GUILD_RAIDS),
        ("GET", "/api/highlights", Permission.VIEW_GUILD_RAIDS),
        ("POST", "/api/highlights", Permission.SUBMIT_HIGHLIGHT),
        ("POST", "/api/applications", Permission.APPLY),
        ("GET", "/api/applications/mine", Permission.APPLY),
        ("POST", "/api/applications/{app_id}/withdraw", Permission.APPLY),
        ("GET", "/api/me/spotlights", Permission.VIEW_GUILD_RAIDS),
        ("POST", "/api/me/spotlights/{sp_id}/consent", Permission.VIEW_GUILD_RAIDS),
        ("GET", "/api/desk", Permission.VIEW_GUILD_RAIDS),
        ("GET", "/api/admin/highlights", Permission.MANAGE_HIGHLIGHTS),
        ("POST", "/api/admin/highlights/{hl_id}/review", Permission.MANAGE_HIGHLIGHTS),
        ("GET", "/api/admin/spotlights", Permission.MANAGE_HIGHLIGHTS),
        ("POST", "/api/admin/spotlights", Permission.MANAGE_HIGHLIGHTS),
        ("POST", "/api/admin/spotlights/{sp_id}/publish", Permission.MANAGE_HIGHLIGHTS),
        ("POST", "/api/admin/spotlights/{sp_id}/retire", Permission.MANAGE_HIGHLIGHTS),
    ]
    + [
        (method, f"{prefix}{path}", perm)
        for prefix in ("/api/admin", "/api/days/{day}/admin")
        for method, path, perm in [
            ("GET", "/applications", Permission.MANAGE_RECRUITMENT),
            ("POST", "/applications/{app_id}/transition", Permission.MANAGE_RECRUITMENT),
            ("POST", "/applications/{app_id}/interview-room", Permission.MANAGE_RECRUITMENT),
            ("GET", "/curation", Permission.MANAGE_POSTS),
            ("POST", "/curation/{post_id}", Permission.MANAGE_POSTS),
            ("POST", "/posts", Permission.MANAGE_POSTS),
            ("PUT", "/posts/{post_id}", Permission.MANAGE_POSTS),
        ]
    ]
    + [
        # A raid night's interview panel is that night's: there is no guild-wide one.
        ("GET", "/api/days/{day}/admin/interview-panel", Permission.MANAGE_RECRUITMENT),
        ("POST", "/api/days/{day}/admin/interview-panel", Permission.MANAGE_RECRUITMENT),
        ("DELETE", "/api/days/{day}/admin/interview-panel/{discord_user_id}", Permission.MANAGE_RECRUITMENT),
        ("GET", "/api/days/{day}/admin/discord-members", Permission.MANAGE_RECRUITMENT),
        # So is its Decisions panel: notes and decisions are made on the night's own routes.
        ("GET", "/api/days/{day}/admin/decisions", Permission.MANAGE_RECRUITMENT),
        ("POST", "/api/days/{day}/admin/applications/{app_id}/notes", Permission.MANAGE_RECRUITMENT),
        ("POST", "/api/days/{day}/admin/applications/{app_id}/decision", Permission.MANAGE_RECRUITMENT),
        # And what it is recruiting: the homepage shows each night's needs on their own.
        ("GET", "/api/days/{day}/admin/recruitment-needs", Permission.MANAGE_RECRUITMENT),
        ("PUT", "/api/days/{day}/admin/recruitment-needs", Permission.MANAGE_RECRUITMENT),
    ]
)
PUBLIC = {("GET", "/api/public/story"), ("GET", "/api/public/recruitment"), ("GET", "/api/public/raid-nights")}
BOT_ROUTES = {
    ("GET", "/api/bot/outbox"),
    ("POST", "/api/bot/outbox/{job_id}/ack"),
    ("POST", "/api/bot/discord-messages"),
    ("POST", "/api/bot/discord-messages/{message_id}/deleted"),
}


def test_every_community_route_is_in_the_matrix() -> None:
    # Read from the community routers themselves, each route's path carrying its router's prefix.
    served = {
        (method, route.path)
        for router in (routes.public, routes.member, routes.day_admin, routes.global_admin, routes.bot)
        for route in router.routes
        if isinstance(route, APIRoute)
        for method in route.methods
    }
    assert served == {(m, p) for m, p, _ in ROUTES} | PUBLIC | BOT_ROUTES
    # And every one of them is served by the app.
    assert {p for _, p in served} <= set(create_app().openapi()["paths"])


def _concrete(path: str, day: str) -> str:
    return (
        path.replace("{day}", day)
        .replace("{app_id}", "999999")
        .replace("{post_id}", "999999")
        .replace("{hl_id}", "999999")
        .replace("{sp_id}", "999999")
        .replace("{discord_user_id}", "999999")
    )


@pytest.mark.parametrize(
    ("who", "route", "day"),
    [(w, r, d) for w, r, d in itertools.product(PRINCIPALS, ROUTES, ("wed", "sun")) if "{day}" in r[1] or d == "wed"],
    ids=lambda v: v if isinstance(v, str) else f"{v[0]} {v[1]}",
)
def test_route_permission_matrix(as_: Any, who: str, route: tuple[str, str, Permission], day: str) -> None:
    """(tier x raid day x endpoint): allowed exactly when the permission table says so, sibling days included."""
    method, path, permission = route
    scoped_day = day if "{day}" in path else None
    allowed = can(PRINCIPALS[who], permission, scoped_day)
    r = as_(who).request(method, _concrete(path, day), json={})
    if allowed:
        # Past the permission check: the empty body or the made-up id fails later, never with 401/403.
        assert r.status_code not in (401, 403), r.text
    else:
        assert r.status_code == 403, r.text


@pytest.mark.parametrize(("method", "path", "_perm"), ROUTES)
def test_anonymous_is_refused_everywhere_but_public(as_: Any, method: str, path: str, _perm: Permission) -> None:
    assert as_(None).request(method, _concrete(path, "wed"), json={}).status_code == 401


@pytest.mark.security
@pytest.mark.parametrize(("method", "path"), sorted(BOT_ROUTES))
@pytest.mark.parametrize(
    "header",
    [
        {},
        {"Authorization": "Bearer wrong"},
        {"Authorization": TOKEN},
        {"Authorization": "Bearer tökén".encode("latin-1")},
    ],
)
def test_bot_routes_need_the_service_token(as_: Any, method: str, path: str, header: dict[str, Any]) -> None:
    r = as_("global officer").request(
        method, _concrete(path, "wed").replace("{job_id}", "1").replace("{message_id}", "1"), json={}, headers=header
    )
    assert r.status_code == 401


@pytest.mark.security
def test_bot_routes_refuse_everything_when_no_token_is_configured(as_: Any, store: CommunityService) -> None:
    client = community_client(store, token="")
    assert client.get("/api/bot/outbox", headers={"Authorization": "Bearer "}).status_code == 401


# ---------------------------------------------------------------- public story


def test_public_story_needs_no_login(as_: Any) -> None:
    r = as_(None).get("/api/public/story")
    assert r.status_code == 200
    body = r.json()
    assert body["guild"] == "Toads"
    assert body["needs"][0]["class_name"] == "Shaman"
    assert body["progression"] == [{"zone": "Serpentshrine Cavern", "killed": 5, "total": 6}]


def test_public_story_shows_only_public_posts(as_: Any) -> None:
    officer = as_("global officer")
    officer.post("/api/admin/posts", json={"title": "Guild only", "body": "Inside news", "visibility": "guild"})
    officer.post("/api/admin/posts", json={"title": "Hello world", "body": "We're recruiting", "visibility": "public"})
    as_("Wednesday officer").post("/api/days/wed/admin/posts", json={"title": "Wed only", "body": "Bring pots"})
    titles = [p["title"] for p in as_(None).get("/api/public/story").json()["posts"]]
    assert titles == ["Hello world"]


# ------------------------------------------------------------ two-way posts


def test_discord_message_waits_for_an_officer(as_: Any) -> None:
    bot = as_(None)
    r = bot.post(
        "/api/bot/discord-messages", json=_discord_msg(ANNOUNCEMENTS, 7001, "Raid moved to 19:00"), headers=BOT
    )
    assert r.status_code == 202
    assert r.json()["status"] == "pending_review"
    raider = as_("Wednesday raider")
    assert raider.get("/api/posts").json() == []

    officer = as_("global officer")
    queue = officer.get("/api/admin/curation").json()
    assert [p["title"] for p in queue] == ["Raid moved to 19:00"]
    officer.post(f"/api/admin/curation/{queue[0]['id']}", json={"action": "publish", "visibility": "guild"})
    feed = raider.get("/api/posts").json()
    assert [(p["title"], p["origin"]) for p in feed] == [("Raid moved to 19:00", "discord")]


def test_raid_day_channel_is_curated_by_that_days_officers(as_: Any) -> None:
    as_(None).post("/api/bot/discord-messages", json=_discord_msg(WED_CHAT, 7002, "Wed: flasks please"), headers=BOT)
    assert as_("global officer").get("/api/admin/curation").json() == []
    queue = as_("Wednesday officer").get("/api/days/wed/admin/curation").json()
    assert len(queue) == 1
    post_id = queue[0]["id"]
    assert as_("Sunday officer").get("/api/days/wed/admin/curation").status_code == 403
    assert as_("Sunday officer").get("/api/days/sun/admin/curation").json() == []
    # A post from another day's queue is reported missing, not forbidden, so ids do not leak.
    r = as_("Sunday officer").post(f"/api/days/sun/admin/curation/{post_id}", json={"action": "publish"})
    assert r.status_code == 404
    # Raid-day officers cannot push anything to the public story.
    r = as_("Wednesday officer").post(
        f"/api/days/wed/admin/curation/{post_id}", json={"action": "publish", "visibility": "public"}
    )
    assert r.status_code == 403
    r = as_("Wednesday officer").post(f"/api/days/wed/admin/curation/{post_id}", json={"action": "publish"})
    assert r.json()["status"] == "published"
    assert [p["title"] for p in as_("Wednesday raider").get("/api/posts").json()] == ["Wed: flasks please"]
    assert as_("Sunday trial").get("/api/posts").json() == []


@pytest.mark.security
def test_unmirrored_channel_is_refused(as_: Any) -> None:
    r = as_(None).post("/api/bot/discord-messages", json=_discord_msg(987654, 1, "officer chat leak"), headers=BOT)
    assert r.status_code == 403


@pytest.mark.security
def test_mass_mentions_are_defanged(as_: Any) -> None:
    r = as_(None).post(
        "/api/bot/discord-messages", json=_discord_msg(ANNOUNCEMENTS, 7003, "@everyone raid now @HERE"), headers=BOT
    )
    assert "@everyone" not in r.json()["body"]
    assert "@HERE" not in r.json()["body"]


def test_edit_after_review_sends_public_post_back_to_review(as_: Any) -> None:
    bot, officer = as_(None), as_("global officer")
    post = bot.post("/api/bot/discord-messages", json=_discord_msg(ANNOUNCEMENTS, 7004, "Recruiting!"), headers=BOT)
    officer.post(f"/api/admin/curation/{post.json()['id']}", json={"action": "publish", "visibility": "public"})
    assert [p["title"] for p in as_(None).get("/api/public/story").json()["posts"]] == ["Recruiting!"]
    edited = bot.post(
        "/api/bot/discord-messages", json=_discord_msg(ANNOUNCEMENTS, 7004, "Something else"), headers=BOT
    )
    assert edited.json()["status"] == "pending_review"
    assert edited.json()["edited_since_review"] is True
    assert as_(None).get("/api/public/story").json()["posts"] == []


def test_edit_after_review_keeps_guild_post_but_flags_it(as_: Any) -> None:
    bot, officer = as_(None), as_("global officer")
    post = bot.post("/api/bot/discord-messages", json=_discord_msg(ANNOUNCEMENTS, 7005, "Tonight"), headers=BOT)
    officer.post(f"/api/admin/curation/{post.json()['id']}", json={"action": "publish"})
    edited = bot.post("/api/bot/discord-messages", json=_discord_msg(ANNOUNCEMENTS, 7005, "Tonight 19:30"), headers=BOT)
    assert edited.json()["status"] == "published"
    assert edited.json()["edited_since_review"] is True


def test_deleting_in_discord_takes_the_post_down(as_: Any) -> None:
    bot, officer = as_(None), as_("global officer")
    post = bot.post("/api/bot/discord-messages", json=_discord_msg(ANNOUNCEMENTS, 7006, "Oops"), headers=BOT)
    officer.post(f"/api/admin/curation/{post.json()['id']}", json={"action": "publish"})
    assert bot.post("/api/bot/discord-messages/7006/deleted", headers=BOT).status_code == 204
    assert as_("Wednesday raider").get("/api/posts").json() == []


def test_hub_post_goes_out_to_discord_and_edits_follow(as_: Any, store: CommunityService) -> None:
    officer, bot = as_("global officer"), as_(None)
    post = officer.post(
        "/api/admin/posts", json={"title": "Patch day", "body": "No raid Wednesday", "publish_to_discord": True}
    ).json()
    jobs = bot.get("/api/bot/outbox", headers=BOT).json()
    assert [(j["job"]["kind"], j["job"]["payload"]["channel_id"]) for j in jobs] == [("post_message", GUILD_POSTS)]
    assert jobs[0]["post"]["title"] == "Patch day"
    bot.post(f"/api/bot/outbox/{jobs[0]['job']['id']}/ack", json={"message_id": 8001}, headers=BOT)
    # Acks are idempotent; a reconnecting bot may send one twice.
    assert bot.post(f"/api/bot/outbox/{jobs[0]['job']['id']}/ack", json={"message_id": 8001}, headers=BOT).is_success
    assert bot.get("/api/bot/outbox", headers=BOT).json() == []
    officer.put(f"/api/admin/posts/{post['id']}", json={"title": "Patch day", "body": "Raid moved to Thursday"})
    jobs = bot.get("/api/bot/outbox", headers=BOT).json()
    assert [(j["job"]["kind"], j["job"]["payload"]["message_id"]) for j in jobs] == [("edit_message", 8001)]
    assert jobs[0]["post"]["body"] == "Raid moved to Thursday"
    assert [a.action for a in store.repo.audit()] == ["post.create", "post.update"]


def test_posts_from_discord_are_edited_in_discord(as_: Any) -> None:
    post = as_(None).post("/api/bot/discord-messages", json=_discord_msg(ANNOUNCEMENTS, 7007, "x"), headers=BOT)
    r = as_("global officer").put(f"/api/admin/posts/{post.json()['id']}", json={"title": "y", "body": "y"})
    assert r.status_code == 409


def test_pinned_posts_come_first(as_: Any, clock: Clock) -> None:
    officer = as_("global officer")
    officer.post("/api/admin/posts", json={"title": "Rules", "body": "Be kind", "pinned": True})
    clock.now += timedelta(hours=1)
    officer.post("/api/admin/posts", json={"title": "News", "body": "Kills"})
    assert [p["title"] for p in as_("Wednesday raider").get("/api/posts").json()] == ["Rules", "News"]


@pytest.mark.security
def test_post_limits_and_unknown_fields(as_: Any) -> None:
    officer = as_("global officer")
    assert officer.post("/api/admin/posts", json={"title": "x" * 101, "body": "b"}).status_code == 422
    assert officer.post("/api/admin/posts", json={"title": "t", "body": "b" * 2001}).status_code == 422
    # Author and origin come from the session and the route, never from the body.
    r = officer.post("/api/admin/posts", json={"title": "t", "body": "b", "author_name": "GM", "origin": "discord"})
    assert r.status_code == 422


# ---------------------------------------------------- applications, interviews


def test_application_to_interview_room(as_: Any, store: CommunityService) -> None:
    applicant, officer, bot = as_("applicant"), as_("Wednesday officer"), as_(None)
    app = applicant.post("/api/applications", json=APPLICATION)
    assert app.status_code == 201, app.text
    app_id = app.json()["id"]
    assert applicant.post("/api/applications", json=APPLICATION).status_code == 409  # one open application

    assert [a["id"] for a in officer.get("/api/days/wed/admin/applications").json()] == [app_id]
    assert as_("Sunday officer").get("/api/days/sun/admin/applications").json() == []
    r = as_("Sunday officer").post(f"/api/days/sun/admin/applications/{app_id}/interview-room")
    assert r.status_code == 404

    room = officer.post(f"/api/days/wed/admin/applications/{app_id}/interview-room")
    assert room.status_code == 202
    assert room.json()["status"] == "interviewing"
    assert officer.post(f"/api/days/wed/admin/applications/{app_id}/interview-room").status_code == 409

    [job] = bot.get("/api/bot/outbox", headers=BOT).json()
    assert job["job"]["kind"] == "create_interview_room"
    payload = job["job"]["payload"]
    assert payload["discord_user_id"] == 10_005
    assert payload["officer_role_ids"] == [12, 900]  # Wednesday officers and the global tier, not Sunday's
    bot.post(f"/api/bot/outbox/{job['job']['id']}/ack", json={"channel_id": 6001}, headers=BOT)
    mine = applicant.get("/api/applications/mine").json()
    assert mine[0]["interview_channel_id"] == 6001

    officer.post(f"/api/days/wed/admin/applications/{app_id}/transition", json={"to": "trial_offered"})
    done = officer.post(
        f"/api/days/wed/admin/applications/{app_id}/transition", json={"to": "accepted", "note": "Welcome!"}
    )
    assert [e["to_status"] for e in done.json()["events"]] == ["applied", "interviewing", "trial_offered", "accepted"]
    [lock] = bot.get("/api/bot/outbox", headers=BOT).json()
    assert lock["job"]["kind"] == "lock_interview_room"
    assert lock["job"]["payload"]["channel_id"] == 6001
    assert [(a.action, a.raid_day) for a in store.repo.audit()] == [
        ("application.interview_room", "wed"),
        ("application.trial_offered", "wed"),
        ("application.accepted", "wed"),
    ]


def test_illegal_transitions_are_refused(as_: Any) -> None:
    app_id = as_("applicant").post("/api/applications", json=APPLICATION).json()["id"]
    officer = as_("global officer")
    r = officer.post(f"/api/admin/applications/{app_id}/transition", json={"to": "trial_offered"})
    assert r.status_code == 409
    assert officer.post(f"/api/admin/applications/{app_id}/transition", json={"to": "withdrawn"}).status_code == 403
    officer.post(f"/api/admin/applications/{app_id}/transition", json={"to": "declined", "note": "Full on healers"})
    assert officer.post(f"/api/admin/applications/{app_id}/transition", json={"to": "interviewing"}).status_code == 409


def test_reapply_after_cooldown(as_: Any, clock: Clock) -> None:
    applicant = as_("applicant")
    app_id = applicant.post("/api/applications", json=APPLICATION).json()["id"]
    as_("global officer").post(f"/api/admin/applications/{app_id}/transition", json={"to": "declined"})
    clock.now += timedelta(days=29)
    assert applicant.post("/api/applications", json=APPLICATION).status_code == 409
    clock.now += timedelta(days=2)
    assert applicant.post("/api/applications", json=APPLICATION).status_code == 201


def test_applicant_withdraws_only_their_own(as_: Any) -> None:
    app_id = as_("applicant").post("/api/applications", json=APPLICATION).json()["id"]
    assert as_("Wednesday raider").post(f"/api/applications/{app_id}/withdraw").status_code == 404
    assert as_("applicant").post(f"/api/applications/{app_id}/withdraw").json()["status"] == "withdrawn"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("character_name", "Moss_beard"),
        ("character_name", "M0ssbeard"),
        ("character_name", "<script>"),
        ("character_name", "A"),
        ("character_name", "Averyveryveryverylongname"),
        ("raid_days", ["fri"]),
        ("raid_days", ["WED"]),
        ("logs_url", "http://fresh.warcraftlogs.com/character/eu/x"),
        ("logs_url", "https://warcraftlogs.com.evil.example/x"),
        ("logs_url", "https://evil.example/?https://warcraftlogs.com"),
        ("logs_url", "https://user@warcraftlogs.com/x"),
        ("logs_url", "javascript:alert(1)"),
        ("experience", "x" * 1001),
        ("why_toads", ""),
        ("why_toads", "x" * 1001),
        ("role", "Bard"),
        ("secondary_role", "Bard"),
        ("secondary_role", "Healer"),  # the same as the primary role
        ("spec", "Fire"),  # not a Shaman spec
        ("secondary_spec", "Restoration"),  # the same as the primary spec
        ("secondary_spec", "Frost"),  # not a Shaman spec
    ],
)
@pytest.mark.security
def test_bad_applications_are_rejected(as_: Any, field: str, value: Any) -> None:
    r = as_("applicant").post("/api/applications", json={**APPLICATION, field: value})
    assert r.status_code == 422
    assert str(value) not in r.text or len(str(value)) < 4


def test_the_recruit_page_sends_only_the_five_questions(as_: Any) -> None:
    body = {k: APPLICATION[k] for k in ("character_name", "class_name", "role", "secondary_role", "why_toads")}
    app = as_("applicant").post("/api/applications", json=body)
    assert app.status_code == 201, app.text
    assert (app.json()["secondary_role"], app.json()["spec"], app.json()["raid_days"]) == ("Ranged", "", [])
    without_secondary = as_("Wednesday raider").post("/api/applications", json={**body, "secondary_role": None})
    assert without_secondary.json()["secondary_role"] is None


def test_an_applicant_names_a_primary_and_a_dual_spec(as_: Any, store: CommunityService) -> None:
    body = {**APPLICATION, "spec": "Restoration", "secondary_spec": "Elemental"}
    app = as_("applicant").post("/api/applications", json=body)
    assert app.status_code == 201, app.text
    assert (app.json()["spec"], app.json()["secondary_spec"]) == ("Restoration", "Elemental")
    dual_only = {**APPLICATION, "spec": "", "secondary_spec": "Elemental"}
    assert as_("Wednesday raider").post("/api/applications", json=dual_only).status_code == 422


@pytest.mark.security
def test_someone_who_left_the_discord_cannot_apply(store: CommunityService) -> None:
    """Sign-in checked the server once; applying checks again, because the room is opened in that server."""
    gone = community_client(store, PRINCIPALS["applicant"], left_discord=frozenset({10_005}))
    r = gone.post("/api/applications", json=APPLICATION)
    assert r.status_code == 403
    assert "Join it" in r.json()["detail"]
    assert store.my_applications(5) == []
    assert store.pending_jobs() == []


def test_named_interviewers_get_a_room_the_moment_someone_applies(as_: Any, store: CommunityService) -> None:
    store.config = store.config.model_copy(update={"interviewers": ["_gallagher", "hadur117"]})
    app = as_("applicant").post("/api/applications", json=APPLICATION).json()
    assert app["status"] == "interviewing"
    assert [e["to_status"] for e in app["events"]] == ["applied", "interviewing"]
    [job] = as_(None).get("/api/bot/outbox", headers=BOT).json()
    payload = job["job"]["payload"]
    assert job["job"]["kind"] == "create_interview_room"
    assert payload["interviewers"] == ["_gallagher", "hadur117"]
    assert payload["officer_role_ids"] == []  # just the applicant and the named interviewers
    assert (payload["discord_user_id"], payload["role"], payload["secondary_role"]) == (10_005, "Healer", "Ranged")
    assert (payload["spec"], payload["secondary_spec"]) == ("Restoration", "")
    assert payload["why_toads"] == APPLICATION["why_toads"]
    # The officer's button is for rooms that have not opened yet.
    r = as_("Wednesday officer").post(f"/api/days/wed/admin/applications/{app['id']}/interview-room")
    assert r.status_code == 409
    assert [(a.action, a.raid_day) for a in store.repo.audit()] == [("application.interview_room", None)]


def test_a_room_built_after_the_application_closed_is_locked(as_: Any, store: CommunityService) -> None:
    store.config = store.config.model_copy(update={"interviewers": ["501"]})
    app_id = as_("applicant").post("/api/applications", json=APPLICATION).json()["id"]
    [job] = as_(None).get("/api/bot/outbox", headers=BOT).json()
    as_("applicant").post(f"/api/applications/{app_id}/withdraw")  # before the bot has built the room
    as_(None).post(f"/api/bot/outbox/{job['job']['id']}/ack", json={"channel_id": 6001}, headers=BOT)
    [lock] = as_(None).get("/api/bot/outbox", headers=BOT).json()
    assert lock["job"]["kind"] == "lock_interview_room"
    assert lock["job"]["payload"]["channel_id"] == 6001


def test_a_late_ack_stays_pending_until_its_lock_is_queued(
    as_: Any, store: CommunityService, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.config = store.config.model_copy(update={"interviewers": ["501"]})
    app_id = as_("applicant").post("/api/applications", json=APPLICATION).json()["id"]
    [job] = store.pending_jobs()
    as_("applicant").post(f"/api/applications/{app_id}/withdraw")
    enqueue = store.repo.enqueue

    def fails(*_: Any) -> Any:
        raise RuntimeError("database went away")

    monkeypatch.setattr(store.repo, "enqueue", fails)
    with pytest.raises(RuntimeError):
        as_(None).post(f"/api/bot/outbox/{job.id}/ack", json={"channel_id": 6001}, headers=BOT)
    assert [j.id for j in store.pending_jobs()] == [job.id]  # the bot will ack it again
    monkeypatch.setattr(store.repo, "enqueue", enqueue)
    as_(None).post(f"/api/bot/outbox/{job.id}/ack", json={"channel_id": 6001}, headers=BOT)
    [lock] = store.pending_jobs()
    assert (lock.kind.value, lock.payload["channel_id"], lock.payload["discord_user_id"]) == (
        "lock_interview_room",
        6001,
        10_005,
    )


@pytest.mark.security
def test_discord_unreachable_while_applying_is_503(store: CommunityService) -> None:
    import httpx
    from toads_api.discord_api import HttpDiscord

    client = community_client(store, PRINCIPALS["applicant"])
    services = client.app.state.services  # type: ignore[attr-defined]

    def down(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route to Discord")

    discord = services.discord
    assert isinstance(discord, HttpDiscord)
    discord._http = httpx.AsyncClient(transport=httpx.MockTransport(down))
    r = client.post("/api/applications", json=APPLICATION)
    assert r.status_code == 503
    assert store.my_applications(5) == []


def test_accented_character_names_are_fine(as_: Any) -> None:
    assert (
        as_("applicant").post("/api/applications", json={**APPLICATION, "character_name": "Fröggë"}).status_code == 201
    )


@pytest.mark.parametrize(
    ("sent", "kept"),
    [
        ("Big Toad", "Big Toad"),
        ("  Big   Toad ", "Big Toad"),
        ("Lily Pad Hopper", "Lily Pad Hopper"),
        ("Ëlùne Pond", "Ëlùne Pond"),
    ],
)
def test_two_word_character_names_are_fine(as_: Any, sent: str, kept: str) -> None:
    r = as_("applicant").post("/api/applications", json={**APPLICATION, "character_name": sent})
    assert r.status_code == 201
    assert r.json()["character_name"] == kept


@pytest.mark.parametrize("name", ["X", "Big Toad2", "Big-Toad", "Big\tToad", "Big\nToad", "Big\u00a0Toad", "A" * 25])
def test_other_character_names_are_refused(as_: Any, name: str) -> None:
    assert as_("applicant").post("/api/applications", json={**APPLICATION, "character_name": name}).status_code == 422


def test_an_application_for_no_night_reaches_only_the_global_tier(as_: Any) -> None:
    app = as_("applicant").post("/api/applications", json={**APPLICATION, "raid_days": []}).json()
    for officer, day in (("Wednesday officer", "wed"), ("Sunday officer", "sun")):
        assert as_(officer).get(f"/api/days/{day}/admin/applications").json() == []
        note = as_(officer).post(f"/api/days/{day}/admin/applications/{app['id']}/notes", json={"body": "Hi"})
        assert note.status_code == 404
    assert [a["id"] for a in as_("global officer").get("/api/admin/applications").json()] == [app["id"]]


def test_one_nights_officers_never_see_or_decide_another_nights_applicants(as_: Any) -> None:
    app = as_("applicant").post("/api/applications", json={**APPLICATION, "raid_days": ["wed"]}).json()
    sun = as_("Sunday officer")
    assert sun.get("/api/days/sun/admin/applications").json() == []
    assert sun.get("/api/days/sun/admin/decisions").json()["waiting"] == []
    assert sun.post(f"/api/days/sun/admin/applications/{app['id']}/notes", json={"body": "Hi"}).status_code == 404
    assert (
        sun.post(f"/api/days/sun/admin/applications/{app['id']}/decision", json={"decision": "reject"}).status_code
        == 404
    )
    assert sun.get("/api/desk").json()["applications_waiting"] == 0
    assert as_("Wednesday officer").get("/api/desk").json()["applications_waiting"] == 1


# --------------------------------------------------------- highlights, spotlights


def test_highlight_review_flow(as_: Any) -> None:
    raider, officer = as_("Wednesday raider"), as_("global officer")
    r = raider.post("/api/highlights", json={"title": "Vashj one-shot", "url": "https://youtu.be/dQw4w9WgXcQ"})
    assert r.status_code == 201
    assert r.json()["provider"] == "youtube"
    assert r.json()["clip_id"] == "dQw4w9WgXcQ"
    assert as_(None).get("/api/public/story").json()["highlights"] == []
    assert [h["title"] for h in officer.get("/api/admin/highlights").json()] == ["Vashj one-shot"]
    officer.post(f"/api/admin/highlights/{r.json()['id']}/review", json={"action": "publish_public"})
    assert [h["title"] for h in as_(None).get("/api/public/story").json()["highlights"]] == ["Vashj one-shot"]


def test_guild_only_highlight_stays_inside(as_: Any) -> None:
    hl = as_("Wednesday raider").post(
        "/api/highlights", json={"title": "Wipe compilation", "url": "https://clips.twitch.tv/FunnyWipeClip"}
    )
    as_("global officer").post(f"/api/admin/highlights/{hl.json()['id']}/review", json={"action": "publish_guild"})
    assert as_(None).get("/api/public/story").json()["highlights"] == []
    assert len(as_("Sunday trial").get("/api/highlights").json()) == 1


@pytest.mark.security
@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "https://evil.example/watch?v=dQw4w9WgXcQ",
        "https://youtube.com.evil.example/watch?v=dQw4w9WgXcQ",
        "http://youtu.be/dQw4w9WgXcQ",
        'https://youtu.be/"><script>',
    ],
)
def test_highlight_urls_outside_the_allowlist_are_refused(as_: Any, url: str) -> None:
    r = as_("Wednesday raider").post("/api/highlights", json={"title": "clip", "url": url})
    assert r.status_code == 422


def test_trials_cannot_submit_highlights(as_: Any) -> None:
    r = as_("Sunday trial").post("/api/highlights", json={"title": "x", "url": "https://youtu.be/dQw4w9WgXcQ"})
    assert r.status_code == 403


def test_highlight_queue_is_capped_per_member(as_: Any) -> None:
    raider = as_("Wednesday raider")
    for _ in range(5):
        raider.post("/api/highlights", json={"title": "x", "url": "https://youtu.be/dQw4w9WgXcQ"})
    r = raider.post("/api/highlights", json={"title": "x", "url": "https://youtu.be/dQw4w9WgXcQ"})
    assert r.status_code == 409


SPOTLIGHT = {
    "member_id": 4,
    "character_name": "Hopscotch",
    "class_name": "Rogue",
    "headline": "Kick machine",
    "body": "Fourteen interrupts on Vashj week.",
}


def test_spotlight_needs_consent(as_: Any) -> None:
    officer, subject = as_("global officer"), as_("Wednesday raider")
    sp = officer.post("/api/admin/spotlights", json=SPOTLIGHT).json()
    assert officer.post(f"/api/admin/spotlights/{sp['id']}/publish").status_code == 409
    assert [s["headline"] for s in subject.get("/api/me/spotlights").json()] == ["Kick machine"]
    assert as_("Sunday trial").post(f"/api/me/spotlights/{sp['id']}/consent", json={"grant": True}).status_code == 404
    subject.post(f"/api/me/spotlights/{sp['id']}/consent", json={"grant": True})
    assert officer.post(f"/api/admin/spotlights/{sp['id']}/publish").json()["status"] == "published"
    assert [s["headline"] for s in as_(None).get("/api/public/story").json()["spotlights"]] == ["Kick machine"]
    # Changing their mind takes it down at once.
    assert subject.post(f"/api/me/spotlights/{sp['id']}/consent", json={"grant": False}).json()["status"] == "retired"
    assert as_(None).get("/api/public/story").json()["spotlights"] == []


def test_spotlight_subject_must_be_a_hub_member(as_: Any) -> None:
    assert (
        as_("global officer").post("/api/admin/spotlights", json={**SPOTLIGHT, "member_id": 424242}).status_code == 422
    )


# ------------------------------------------------------------ raid leader desk


def test_desk_counts_only_the_officers_days(as_: Any) -> None:
    as_("applicant").post("/api/applications", json={**APPLICATION, "raid_days": ["sun"]})
    as_(None).post("/api/bot/discord-messages", json=_discord_msg(WED_CHAT, 7100, "wed thing"), headers=BOT)
    wed = as_("Wednesday officer").get("/api/desk").json()
    assert wed == {
        "applications_waiting": 0,
        "posts_to_curate": 1,
        "highlights_to_review": 0,
        "spotlights_awaiting_consent": 0,
    }
    assert as_("Sunday officer").get("/api/desk").json()["applications_waiting"] == 1
    assert as_("global officer").get("/api/desk").json()["applications_waiting"] == 1
    assert set(as_("Wednesday raider").get("/api/desk").json().values()) == {0}


def test_each_night_s_officers_set_its_recruitment_needs(as_: Any) -> None:
    needs = {"needs": [{"spec_id": "druid-guardian", "priority": "high"}, {"spec_id": "priest-shadow"}]}
    assert as_("Wednesday officer").put("/api/days/sun/admin/recruitment-needs", json=needs).status_code == 403
    assert as_("Wednesday raider").put("/api/days/wed/admin/recruitment-needs", json=needs).status_code == 403
    saved = as_("Sunday officer").put("/api/days/sun/admin/recruitment-needs", json=needs)
    assert saved.status_code == 200
    assert saved.json() == {
        "raid_day": "sun",
        "needs": [
            {
                "spec_id": "druid-guardian",
                "class_name": "Druid",
                "spec": "Guardian",
                "role": "Tank",
                "priority": "high",
                "secondary_spec_id": None,
                "secondary_spec": None,
            },
            {
                "spec_id": "priest-shadow",
                "class_name": "Priest",
                "spec": "Shadow",
                "role": "Ranged",
                "priority": "medium",
                "secondary_spec_id": None,
                "secondary_spec": None,
            },
        ],
    }
    assert as_("global officer").get("/api/days/sun/admin/recruitment-needs").json() == saved.json()
    # Wednesday's demo need is untouched, and the homepage reads every night's at once without a login.
    public = as_(None).get("/api/public/recruitment").json()
    assert [(n["spec"], n["raid_days"]) for n in public] == [
        ("Restoration", ["wed"]),
        ("Guardian", ["sun"]),
        ("Shadow", ["sun"]),
    ]
    # An empty list says the night is full.
    assert as_("Sunday officer").put("/api/days/sun/admin/recruitment-needs", json={"needs": []}).json()["needs"] == []
    assert [n["raid_days"] for n in as_(None).get("/api/public/recruitment").json()] == [["wed"]]


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"needs": [{"spec_id": "druid-moonkin"}]}, 422),
        ({"needs": [{"spec_id": "mage-fire"}, {"spec_id": "mage-fire"}]}, 422),
        ({"needs": [{"spec_id": "mage-fire", "priority": "urgent"}]}, 422),
        ({"needs": [{"spec_id": "mage-fire", "raid_days": ["wed"]}]}, 422),
    ],
)
def test_bad_recruitment_needs_are_refused(as_: Any, body: dict[str, Any], status: int) -> None:
    assert as_("global officer").put("/api/days/wed/admin/recruitment-needs", json=body).status_code == status


def test_public_needs_follow_night_order_and_leave_out_what_officers_cannot_edit() -> None:
    from toads_api.community.demo import MEMBERS, demo_service
    from toads_api.community.repository import InMemoryCommunityRepository
    from toads_api.community.schemas import NeedPick, Priority, RecruitmentNeed

    repo = InMemoryCommunityRepository(members=dict(MEMBERS))
    svc = demo_service(lambda: datetime(2026, 11, 1, tzinfo=UTC), repo)
    tank = RecruitmentNeed(class_name="Warrior", spec="Protection", role=Role.TANK, priority=Priority.HIGH)
    odd = RecruitmentNeed(class_name="Druid", spec="Moonkin", role=Role.RANGED, priority=Priority.LOW)
    repo.set_night_needs("sun", [tank, tank, odd])
    # An older guild-wide row, for every night: no night's officers can see or change it, so it is not shown.
    repo.needs_list.append(tank.model_copy(update={"raid_days": []}))
    # Wednesday is saved after Sunday, yet comes first: nights in config order.
    svc.set_night_needs(1, "wed", [NeedPick(spec_id="mage-fire")])
    assert [(n.spec, n.raid_days) for n in svc.needs()] == [("Fire", ["wed"]), ("Protection", ["sun"])]
    assert [n.spec_id for n in svc.night_needs("sun").needs] == ["warrior-protection"]


def test_a_night_recruits_any_spec_of_a_class_and_dual_spec_recruits() -> None:
    from toads_api.community.demo import MEMBERS, demo_service
    from toads_api.community.repository import InMemoryCommunityRepository
    from toads_api.community.schemas import NeedPick, Priority, RecruitmentNeed

    repo = InMemoryCommunityRepository(members=dict(MEMBERS))
    svc = demo_service(lambda: datetime(2026, 11, 1, tzinfo=UTC), repo)
    picks = [
        NeedPick(spec_id="mage"),
        NeedPick(spec_id="druid", priority=Priority.HIGH),
        NeedPick(spec_id="paladin-holy", secondary_spec_id="paladin-retribution"),
    ]
    listed = svc.set_night_needs(1, "sun", picks).needs
    assert [(n.spec_id, n.spec, n.role, n.secondary_spec_id, n.secondary_spec) for n in listed] == [
        ("mage", "", Role.RANGED, None, None),
        ("druid", "", None, None, None),
        ("paladin-holy", "Holy", Role.HEALER, "paladin-retribution", "Retribution"),
    ]
    sunday = [(n.class_name, n.spec, n.secondary_spec) for n in svc.needs() if n.raid_days == ["sun"]]
    assert sunday == [("Mage", "", None), ("Druid", "", None), ("Paladin", "Holy", "Retribution")]
    for bad in (
        [NeedPick(spec_id="mage", secondary_spec_id="mage-fire")],  # a class has no primary spec to pair
        [NeedPick(spec_id="mage-fire", secondary_spec_id="druid-balance")],  # another class's spec
        [NeedPick(spec_id="mage-fire", secondary_spec_id="mage-fire")],  # the same spec
        [NeedPick(spec_id="mage-fire", secondary_spec_id="mage-nope")],
        [NeedPick(spec_id="bard")],
    ):
        with pytest.raises(Invalid):
            svc.set_night_needs(1, "sun", bad)
    # Rows the officers cannot read back are left out: an unknown class, or a dual spec that is not the class's own.
    repo.needs_list += [
        RecruitmentNeed(class_name="Bard", spec="", role=None, priority=Priority.LOW, raid_days=["sun"]),
        RecruitmentNeed(
            class_name="Mage",
            spec="Fire",
            role=Role.RANGED,
            priority=Priority.LOW,
            raid_days=["sun"],
            secondary_spec="Holy",
        ),
        RecruitmentNeed(
            class_name="Mage", spec="", role=None, priority=Priority.LOW, raid_days=["sun"], secondary_spec="Fire"
        ),
    ]
    assert [n.spec_id for n in svc.night_needs("sun").needs] == ["mage", "druid", "paladin-holy"]


def test_recruitment_needs_need_a_real_night(as_: Any) -> None:
    assert as_("global officer").get("/api/days/fri/admin/recruitment-needs").status_code == 404


# --------------------------------------------------------- decisions panel


def _apply(as_: Any, store: CommunityService, *, room: bool = True) -> int:
    app_id: int = as_("applicant").post("/api/applications", json=APPLICATION).json()["id"]
    if room:
        as_("Wednesday officer").post(f"/api/days/wed/admin/applications/{app_id}/interview-room")
        [job] = store.pending_jobs()
        as_(None).post(f"/api/bot/outbox/{job.id}/ack", json={"channel_id": 6001}, headers=BOT)
    return app_id


def test_officers_note_an_application_and_see_it_on_their_nights_panel(
    as_: Any, store: CommunityService, clock: Clock
) -> None:
    app_id = _apply(as_, store)
    officer = as_("Wednesday officer")
    r = officer.post(f"/api/days/wed/admin/applications/{app_id}/notes", json={"body": "  Great logs  "})
    assert r.status_code == 201, r.text
    assert r.json()["author_name"] == "Croakley"
    assert r.json()["body"] == "Great logs"
    clock.now += timedelta(minutes=3)
    as_("global officer").post(f"/api/days/sun/admin/applications/{app_id}/notes", json={"body": "x"})  # not Sunday's
    as_("global officer").post(f"/api/days/wed/admin/applications/{app_id}/notes", json={"body": "Free Wednesdays"})
    board = officer.get("/api/days/wed/admin/decisions").json()
    assert board["raid_day"] == "wed"
    assert board["decided"] == []
    [card] = board["waiting"]
    assert card["application"]["interview_room_url"] == "https://discord.com/channels/77/6001"
    assert [n["body"] for n in card["notes"]] == ["Great logs", "Free Wednesdays"]
    assert "author_id" not in card["notes"][0]
    assert as_("global officer").get("/api/days/fri/admin/decisions").status_code == 404


@pytest.mark.parametrize("body", [{"body": ""}, {"body": "   "}, {"body": "x" * 1001}, {"body": "ok", "pin": True}])
def test_bad_notes_are_refused(as_: Any, store: CommunityService, body: dict[str, Any]) -> None:
    app_id = _apply(as_, store, room=False)
    r = as_("Wednesday officer").post(f"/api/days/wed/admin/applications/{app_id}/notes", json=body)
    assert r.status_code == 422


def test_rejecting_declines_and_deletes_the_room(as_: Any, store: CommunityService, clock: Clock) -> None:
    app_id = _apply(as_, store)
    officer = as_("Wednesday officer")
    clock.now += timedelta(hours=1)
    r = officer.post(f"/api/days/wed/admin/applications/{app_id}/decision", json={"decision": "reject"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "declined"
    [job] = store.pending_jobs()
    assert (job.kind.value, job.payload["channel_id"]) == ("close_interview_room", 6001)
    board = officer.get("/api/days/wed/admin/decisions").json()
    assert board["waiting"] == []
    assert board["decided"][0]["decided_at"] == "2026-09-26T19:00:00Z"
    note = officer.post(f"/api/days/wed/admin/applications/{app_id}/notes", json={"body": "late"})
    assert note.status_code == 409
    assert [a.action for a in store.repo.audit()][-1] == "application.declined"
    # The applicant can apply again after the cooldown, as with any decline.
    assert as_("applicant").post("/api/applications", json=APPLICATION).status_code == 409


def test_a_room_the_bot_cannot_delete_is_locked_instead(as_: Any, store: CommunityService) -> None:
    app_id = _apply(as_, store)
    as_("Wednesday officer").post(f"/api/days/wed/admin/applications/{app_id}/decision", json={"decision": "reject"})
    [close] = store.pending_jobs()
    as_(None).post(
        f"/api/bot/outbox/{close.id}/ack", json={"error": "Discord refused: 403 Missing Access"}, headers=BOT
    )
    [lock] = store.pending_jobs()
    assert (lock.kind.value, lock.payload["channel_id"]) == ("lock_interview_room", 6001)
    [card] = as_("Wednesday officer").get("/api/days/wed/admin/decisions").json()["decided"]
    assert card["notes"][0]["body"].startswith("Could not delete the interview room, so it was locked instead")


def test_a_room_built_after_accepting_still_gets_the_welcome(as_: Any, store: CommunityService) -> None:
    from dataclasses import replace

    store.raid_days = replace(store.raid_days, raider_roles={"wed": (41,)})
    app_id = _apply(as_, store, room=False)
    as_("Wednesday officer").post(f"/api/days/wed/admin/applications/{app_id}/interview-room")
    [room] = store.pending_jobs()
    r = as_("Wednesday officer").post(
        f"/api/days/wed/admin/applications/{app_id}/decision", json={"decision": "accept"}
    )
    assert r.status_code == 200
    as_(None).post(f"/api/bot/outbox/{room.id}/ack", json={"channel_id": 6001}, headers=BOT)
    kinds = [(j.kind.value, j.payload.get("role_ids"), j.payload.get("channel_id")) for j in store.pending_jobs()]
    assert kinds == [
        ("welcome_recruit", [41], None),
        ("lock_interview_room", None, 6001),
        ("welcome_recruit", [], 6001),
    ]


def test_decided_applications_leave_the_panel_after_two_weeks(as_: Any, store: CommunityService, clock: Clock) -> None:
    app_id = _apply(as_, store, room=False)
    as_("Wednesday officer").post(f"/api/days/wed/admin/applications/{app_id}/decision", json={"decision": "reject"})
    clock.now += timedelta(days=14)
    assert as_("Wednesday officer").get("/api/days/wed/admin/decisions").json()["decided"] == []


def test_accepting_gives_the_nights_raider_roles(as_: Any, store: CommunityService) -> None:
    from dataclasses import replace

    store.raid_days = replace(store.raid_days, raider_roles={"wed": (41,), "sun": (51,)})
    app_id = _apply(as_, store)
    r = as_("global officer").post(f"/api/days/wed/admin/applications/{app_id}/decision", json={"decision": "accept"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "accepted"
    lock, welcome = store.pending_jobs()
    assert lock.kind.value == "lock_interview_room"
    assert welcome.kind.value == "welcome_recruit"
    assert welcome.payload["role_ids"] == [41]
    r = as_(None).post(f"/api/bot/outbox/{welcome.id}/ack", json={"error": "Missing Permissions"}, headers=BOT)
    assert r.status_code == 200
    [card] = as_("Wednesday officer").get("/api/days/wed/admin/decisions").json()["decided"]
    assert [(n["author_name"], n["body"]) for n in card["notes"]] == [
        (None, "Could not welcome Mossbeard for Wednesday: Missing Permissions")
    ]


def test_accepting_without_a_room_or_a_role_leaves_a_note(as_: Any, store: CommunityService) -> None:
    app_id = _apply(as_, store, room=False)
    r = as_("Wednesday officer").post(
        f"/api/days/wed/admin/applications/{app_id}/decision", json={"decision": "accept"}
    )
    assert r.json()["status"] == "accepted"
    assert store.pending_jobs() == []
    [card] = as_("Wednesday officer").get("/api/days/wed/admin/decisions").json()["decided"]
    assert "give Mossbeard theirs by hand" in card["notes"][0]["body"]


def test_decisions_are_refused_outside_the_night_and_after_withdrawing(as_: Any, store: CommunityService) -> None:
    app_id = _apply(as_, store, room=False)
    sunday = as_("Sunday officer")
    r = sunday.post(f"/api/days/sun/admin/applications/{app_id}/decision", json={"decision": "reject"})
    assert r.status_code == 404
    r = as_("Wednesday officer").post(f"/api/days/wed/admin/applications/{app_id}/decision", json={"decision": "maybe"})
    assert r.status_code == 422
    as_("applicant").post(f"/api/applications/{app_id}/withdraw")
    r = as_("Wednesday officer").post(
        f"/api/days/wed/admin/applications/{app_id}/decision", json={"decision": "accept"}
    )
    assert r.status_code == 409


# ------------------------------------------------------- interview panels


def _panel(as_: Any, who: str, day: str, *discord_ids: int) -> dict[str, Any]:
    body: dict[str, Any] = {}
    for discord_id in discord_ids:
        r = as_(who).post(f"/api/days/{day}/admin/interview-panel", json={"discord_user_id": str(discord_id)})
        assert r.status_code == 201, r.text
        body = r.json()
    return body


def test_the_recruit_page_offers_each_raid_night(as_: Any) -> None:
    assert as_(None).get("/api/public/raid-nights").json() == [
        {"id": "wed", "name": "Wednesday"},
        {"id": "thu", "name": "Thursday"},
        {"id": "sun", "name": "Sunday"},
    ]


def test_officers_find_discord_members_to_put_on_their_panel(as_: Any) -> None:
    r = as_("Sunday officer").get("/api/days/sun/admin/discord-members", params={"q": "ribb"})
    assert r.status_code == 200
    assert r.json() == [{"discord_user_id": "10001", "username": "ribbitz", "display_name": "ribbitz"}]
    assert as_("Sunday officer").get("/api/days/sun/admin/discord-members", params={"q": ""}).status_code == 422


def test_a_sunday_applicant_gets_the_sunday_panel(as_: Any, store: CommunityService) -> None:
    store.config = store.config.model_copy(update={"interviewers": ["_gallagher"]})
    _panel(as_, "Wednesday officer", "wed", 10_001)
    panel = _panel(as_, "Sunday officer", "sun", 10_002, 10_003)
    assert [i["username"] for i in panel["interviewers"]] == ["croakley", "pondkeeper"]
    assert panel["fallback"] == ["_gallagher"]
    app = as_("applicant").post("/api/applications", json={**APPLICATION, "raid_days": ["sun"]}).json()
    assert app["status"] == "interviewing"
    [job] = store.pending_jobs()
    assert job.payload["interviewers"] == ["10002", "10003"]
    assert job.payload["officer_role_ids"] == []
    assert [(a.action, a.raid_day) for a in store.repo.audit()][-1] == ("application.interview_room", None)


def test_a_night_without_a_panel_falls_back_to_the_configured_interviewers(as_: Any, store: CommunityService) -> None:
    store.config = store.config.model_copy(update={"interviewers": ["_gallagher", "hadur117"]})
    _panel(as_, "Sunday officer", "sun", 10_002)
    as_("applicant").post("/api/applications", json=APPLICATION)  # Wednesday, which has no panel
    [job] = store.pending_jobs()
    assert job.payload["interviewers"] == ["_gallagher", "hadur117"]


def test_with_no_panel_and_no_configured_interviewers_officers_open_rooms(as_: Any, store: CommunityService) -> None:
    app = as_("applicant").post("/api/applications", json=APPLICATION).json()
    assert app["status"] == "applied"
    assert store.pending_jobs() == []


def test_officers_take_people_off_their_panel(as_: Any, store: CommunityService) -> None:
    _panel(as_, "global officer", "wed", 10_001, 10_002)
    r = as_("Wednesday officer").delete("/api/days/wed/admin/interview-panel/10001")
    assert r.status_code == 200
    assert [i["discord_user_id"] for i in r.json()["interviewers"]] == ["10002"]
    assert as_("Wednesday officer").delete("/api/days/wed/admin/interview-panel/10001").status_code == 404
    assert [a.action for a in store.repo.audit()] == [
        "recruitment.panel_add",
        "recruitment.panel_add",
        "recruitment.panel_remove",
    ]


def test_a_panel_refuses_doubles_strangers_and_unknown_nights(as_: Any, store: CommunityService) -> None:
    _panel(as_, "Wednesday officer", "wed", 10_001)
    again = as_("Wednesday officer").post("/api/days/wed/admin/interview-panel", json={"discord_user_id": "10001"})
    assert again.status_code == 409
    stranger = as_("Wednesday officer").post("/api/days/wed/admin/interview-panel", json={"discord_user_id": "424242"})
    assert stranger.status_code == 422
    assert "not in the Toads Discord" in stranger.json()["detail"]
    nowhere = as_("global officer").get("/api/days/fri/admin/interview-panel")
    assert nowhere.status_code == 404


def test_a_panel_has_room_for_ten(as_: Any, store: CommunityService) -> None:
    from toads_api.community.schemas import Interviewer

    store.repo.set_interview_panel(
        "wed",
        [Interviewer(discord_user_id=str(20_000 + i), username=f"u{i}", display_name=f"U{i}") for i in range(10)],
        1,
    )
    r = as_("Wednesday officer").post("/api/days/wed/admin/interview-panel", json={"discord_user_id": "10001"})
    assert r.status_code == 409


def test_a_new_raid_night_gets_its_own_panel_from_config_alone(store: CommunityService) -> None:
    """Thursday joined the week: adding it to config/raid_days.yaml is all recruitment needs."""
    from dataclasses import replace

    from toads_api.community.schemas import ApplicationCreate, Interviewer

    store.raid_days = replace(
        store.raid_days,
        day_ids=store.raid_days.day_ids | {"thu"},
        day_names={"wed": "Wednesday", "thu": "Thursday", "sun": "Sunday"},
    )
    assert [n.name for n in store.raid_nights()] == ["Wednesday", "Thursday", "Sunday"]
    store.add_interviewer(1, "thu", Interviewer(discord_user_id="10003", username="pondkeeper", display_name="Pond"))
    app = store.apply(5, ApplicationCreate.model_validate({**APPLICATION, "raid_days": ["thu"]}))
    assert app.status.value == "interviewing"
    [job] = store.pending_jobs()
    assert job.payload["interviewers"] == ["10003"]
