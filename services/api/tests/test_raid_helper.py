"""Raid-Helper's API client and reading what officers paste (docs/absences.md "Raid-Helper"). Signing off absences
end to end is tests/features/hub_absence.feature (REQ-HUB-ABSENCE-007, -008)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import httpx
import pytest
from pydantic import SecretStr
from toads_api.absences.raid_helper import Action, Outcome, RaidHelperSync, event_id_from
from toads_api.absences.repository import InMemoryAbsenceRepository
from toads_api.absences.service import AbsenceError, AbsenceService
from toads_api.raid_helper_api import HttpRaidHelper, RaidHelperError, parse_event
from toads_api.testing.fake_raid_helper import FakeRaidHelper

EVENT = "1300000000000000001"
KEY = "server-key"


@pytest.mark.parametrize(
    "text",
    [
        EVENT,
        f" {EVENT} ",
        f"https://raid-helper.dev/event/{EVENT}",
        f"https://discord.com/channels/123456789012345678/223456789012345678/{EVENT}",
    ],
)
def test_event_id_from_ids_and_links(text: str) -> None:
    assert event_id_from(text) == EVENT


@pytest.mark.parametrize("text", ["", "next wednesday", "https://raid-helper.dev/event/123"])
def test_event_id_from_refuses_anything_else(text: str) -> None:
    with pytest.raises(AbsenceError) as exc:
        event_id_from(text)
    assert exc.value.status == 422


def test_parse_event_reads_both_spellings() -> None:
    event = parse_event(
        {
            "id": EVENT,
            "title": "Karazhan",
            "serverId": "77",
            "startTime": 1792607400,
            "signUps": [
                {"id": 9, "userId": "5001", "name": "Ribbit", "className": "Tank"},
                {"id": 10, "name": "Fake", "className": "Melee"},
                "not a sign-up",
            ],
        }
    )
    assert (event.id, event.title, event.server_id) == (EVENT, "Karazhan", 77)
    assert event.start == datetime.fromtimestamp(1792607400, UTC)
    assert [(s.id, s.user_id, s.class_name) for s in event.signups] == [("9", 5001, "Tank"), ("10", None, "Melee")]
    older = parse_event({"raidId": EVENT, "serverid": "77", "unixtime": 1, "signups": [{"userid": "5", "class": "X"}]})
    assert (older.id, older.server_id, older.signups[0].user_id, older.signups[0].class_name) == (EVENT, 77, 5, "X")
    assert parse_event({"starttime": "1"}).start == datetime.fromtimestamp(1, UTC)
    for bad in ({"id": EVENT}, {"startTime": "soon"}, {"startTime": 10**20}):
        with pytest.raises(RaidHelperError):
            parse_event(bad)


def _client(handler: httpx.MockTransport) -> HttpRaidHelper:
    return HttpRaidHelper(httpx.AsyncClient(transport=handler), SecretStr(KEY), "https://rh.test/api/v4/")


@pytest.mark.anyio
async def test_http_client_sends_the_key_and_the_documented_bodies() -> None:
    seen: list[tuple[str, str, str | None, object]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        seen.append((request.method, request.url.path, request.headers.get("authorization"), body))
        if request.method == "GET":
            return httpx.Response(200, json={"id": EVENT, "startTime": 1, "signUps": []})
        return httpx.Response(200, json={"status": "success"})

    api = _client(httpx.MockTransport(handle))
    assert (await api.event(EVENT)).id == EVENT
    await api.add_signup(EVENT, 5001, "Absence", "Absence reported on the toads hub")
    await api.change_signup(EVENT, "9", "Absence")
    assert seen == [
        ("GET", f"/api/v4/events/{EVENT}", KEY, None),
        (
            "POST",
            f"/api/v4/events/{EVENT}/signups",
            KEY,
            {"userId": "5001", "className": "Absence", "notify": False, "reason": "Absence reported on the toads hub"},
        ),
        ("PATCH", f"/api/v4/events/{EVENT}/signups/9", KEY, {"className": "Absence"}),
    ]


@pytest.mark.parametrize(
    ("response", "message", "status"),
    [
        (httpx.Response(404, json={"reason": "Event not found"}), "Raid-Helper answered 404: Event not found", 404),
        (httpx.Response(401, text="nope"), "Raid-Helper answered 401: the API key was refused", 401),
        (httpx.Response(500, text="oops"), "Raid-Helper answered 500", 500),
        (httpx.Response(200, json=[1, 2]), "Raid-Helper sent something that is not an event", 502),
        (httpx.Response(200, text=""), "Raid-Helper sent something that is not an event", 502),
    ],
)
@pytest.mark.anyio
async def test_http_client_turns_refusals_into_errors(response: httpx.Response, message: str, status: int) -> None:
    api = _client(httpx.MockTransport(lambda _: response))
    with pytest.raises(RaidHelperError) as exc:
        await api.event(EVENT)
    assert exc.value.message.startswith(message)
    assert exc.value.status == status
    assert KEY not in exc.value.message


@pytest.mark.anyio
async def test_http_client_says_when_raid_helper_is_unreachable() -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    with pytest.raises(RaidHelperError) as exc:
        await _client(httpx.MockTransport(fail)).event(EVENT)
    assert exc.value.status == 0


TODAY = date(2026, 10, 19)  # a Monday
NOW = datetime(2026, 10, 19, 12, tzinfo=UTC)


def _sync(api: FakeRaidHelper | None) -> tuple[RaidHelperSync, AbsenceService]:
    absences = AbsenceService(
        InMemoryAbsenceRepository(), lambda ids: {i: f"Toad {i}" for i in ids}, {"wed": 2}, lambda: TODAY
    )
    sync = RaidHelperSync(
        absences,
        api,
        lambda ids: {i: 5000 + i for i in ids if i != 9},
        {"wed": 2},
        {"wed": "Wednesday"},
        77,
        ZoneInfo("Europe/Paris"),
        now=lambda: NOW,
    )
    return sync, absences


@pytest.mark.anyio
async def test_members_without_a_discord_id_and_raid_helper_errors_are_handled() -> None:
    api = FakeRaidHelper()
    api.add_event(EVENT, datetime(2026, 10, 21, 18, 30, tzinfo=UTC), 77)
    sync, absences = _sync(api)
    absences.report(1, "wed", date(2026, 10, 21), date(2026, 10, 21), "Away")
    absences.report(9, "wed", date(2026, 10, 21), date(2026, 10, 21), "Away")
    plan = await sync.plan("wed", EVENT)
    assert [(s.member_id, s.action, s.outcome) for s in plan.sign_offs] == [(1, Action.ADD, Outcome.PLANNED)]

    class Broken(FakeRaidHelper):
        async def event(self, event_id: str) -> object:  # type: ignore[override]
            raise RaidHelperError("Raid-Helper answered 500", status=500)

    broken, _ = _sync(Broken())
    with pytest.raises(AbsenceError) as exc:
        await broken.plan("wed", EVENT)
    assert (exc.value.status, exc.value.message) == (502, "Raid-Helper answered 500")
    off, _ = _sync(None)
    assert not off.configured
    with pytest.raises(AbsenceError) as exc:
        await off.plan("wed", EVENT)
    assert exc.value.status == 503


@pytest.mark.anyio
async def test_events_started_or_on_no_known_server_are_refused() -> None:
    api = FakeRaidHelper()
    api.add_event("1300000000000000002", datetime(2026, 10, 19, 11, tzinfo=UTC), 77)  # today, started an hour ago
    api.add_event("1300000000000000003", datetime(2026, 10, 21, 18, 30, tzinfo=UTC), None)
    sync, _ = _sync(api)
    for event, message in (
        ("1300000000000000002", "That event has already started"),
        ("1300000000000000003", "That event is on another Discord server"),
    ):
        with pytest.raises(AbsenceError) as exc:
            await sync.plan("mon", event)
        assert (exc.value.status, exc.value.message) == (422, message)


@pytest.mark.anyio
async def test_every_sign_up_a_member_holds_is_moved_to_absence() -> None:
    api = FakeRaidHelper()
    api.add_event(EVENT, datetime(2026, 10, 21, 18, 30, tzinfo=UTC), 77)
    api.sign_up(EVENT, 5001, "Tank")
    api.sign_up(EVENT, 5001, "Melee")
    api.sign_up(EVENT, 5002, "Absence")
    sync, absences = _sync(api)
    absences.report(1, "wed", date(2026, 10, 21), date(2026, 10, 21), "Away")
    absences.report(2, "wed", date(2026, 10, 21), date(2026, 10, 21), "Away")
    plan = await sync.plan("wed", EVENT)
    assert [(s.action, s.current_class) for s in plan.sign_offs] == [
        (Action.SWITCH, "Tank, Melee"),
        (Action.ALREADY, "Absence"),
    ]
    await sync.send("wed", EVENT)
    assert [s.class_name for s in api.events[EVENT].signups] == ["Absence"] * 3
