"""REQ-HUB-ASSIGN-*: raid assignment sheets, kept per raid night (docs/assignments.md).

Thin steps over the `hub` fixture (root conftest.py): the real API wired to the fake Discord server.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
from hub_db import AuditEntry
from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy import select

from conftest import Hub

FEATURES = Path(__file__).resolve().parents[1] / "features"
scenarios(str(FEATURES / "hub_assign.feature"))

WEB = Path(__file__).resolve().parents[2] / "apps" / "web" / "src"
BOT = {"authorization": "Bearer test-service-token"}


@pytest.fixture
def world() -> dict[str, Any]:
    return {}


def _sheets(hub: Hub, sid: str, day: str = "wed") -> list[dict[str, Any]]:
    r = hub.get(f"/api/days/{day}/assignments", sid)
    assert r.status_code == 200, r.text
    sheets: list[dict[str, Any]] = r.json()["sheets"]
    return sheets


def _sheet(hub: Hub, world: dict[str, Any]) -> dict[str, Any]:
    return next(s for s in _sheets(hub, world["officer"]) if s["id"] == world["sheet"]["id"])


def _save(hub: Hub, sid: str, sheet: dict[str, Any], **changes: Any) -> httpx.Response:
    body = {k: sheet[k] for k in ("revision", "title", "shared", "notes", "groups")} | changes
    return hub.put(f"/api/days/wed/assignments/{sheet['id']}", sid, body)


def _one(who: str, marker: str = "", notes: str = "") -> dict[str, Any]:
    return {"rows": [{"who": who, "to": "", "marker": marker}], "notes": notes}


@given("a Wednesday officer")
def a_day_officer(hub: Hub, world: dict[str, Any]) -> None:
    world["officer_user"] = hub.user(("wed", "officer"))
    world["officer"] = hub.login(world["officer_user"])


@when(parsers.parse('the Wednesday officer starts a sheet called "{title}"'))
def starts_sheet(hub: Hub, world: dict[str, Any], title: str) -> None:
    r = hub.post("/api/days/wed/assignments", world["officer"], {"title": title})
    assert r.status_code == 201, r.text
    world["sheet"] = r.json()


@when(parsers.parse('saves "{who}" on "{group}" with the "{marker}" marker and the notes "{notes}"'))
def saves_line(hub: Hub, world: dict[str, Any], who: str, group: str, marker: str, notes: str) -> None:
    r = _save(hub, world["officer"], world["sheet"], groups={group: _one(who, marker, notes)})
    assert r.status_code == 200, r.text
    world["sheet"] = r.json()


@given(parsers.parse('a Wednesday sheet called "{title}" with "{who}" on "{group}"'))
def a_sheet(hub: Hub, world: dict[str, Any], title: str, who: str, group: str) -> None:
    starts_sheet(hub, world, title)
    r = _save(hub, world["officer"], world["sheet"], groups={group: _one(who)})
    assert r.status_code == 200, r.text
    world["sheet"] = r.json()


@then(
    parsers.parse(
        'another Wednesday officer sees sheet "{title}" with "{who}" on "{group}" with the "{marker}" marker and '
        'the notes "{notes}"'
    )
)
def another_sees(hub: Hub, world: dict[str, Any], title: str, who: str, group: str, marker: str, notes: str) -> None:
    [sheet] = _sheets(hub, hub.login(hub.user(("wed", "officer"))))
    assert sheet["id"] == world["sheet"]["id"] > 0
    assert sheet["title"] == title
    assert sheet["groups"] == {group: _one(who, marker, notes)}


@then(parsers.parse('the audit log records "{first}" and "{second}" for Wednesday'))
def audit_records(hub: Hub, first: str, second: str) -> None:
    with hub.db() as db:
        entries = db.scalars(select(AuditEntry).where(AuditEntry.action.in_([first, second]))).all()
    assert sorted((e.action, e.raid_day_id) for e in entries) == [(first, "wed"), (second, "wed")]


@when(
    parsers.parse(
        'the Wednesday officer loads a Raid-Helper export seating "{a}" as "{a_class}" "{a_spec}" and "{b}" as '
        '"{b_class}" "{b_spec}"'
    )
)
def loads_export(
    hub: Hub, world: dict[str, Any], a: str, a_class: str, a_spec: str, b: str, b_class: str, b_spec: str
) -> None:
    export = {
        "slots": [
            {"name": a, "userId": "101", "className": a_class, "specName": a_spec, "color": "#C69B6D"},
            {"name": b, "userId": "102", "className": b_class, "specName": b_spec, "color": "#F48CBA"},
            {"name": "Latecomer", "userId": "103", "className": "Mage", "specName": "Frost", "isConfirmed": False},
        ]
    }
    r = hub.post(f"/api/days/wed/assignments/{world['sheet']['id']}/roster", world["officer"], export)
    assert r.status_code == 200, r.text
    world["import"] = r.json()


@then(parsers.parse('the sheet\'s roster is "{a}" as a "{a_spec}" "{a_role}" and "{b}" as a "{b_spec}" "{b_role}"'))
def roster_is(
    hub: Hub, world: dict[str, Any], a: str, a_spec: str, a_role: str, b: str, b_spec: str, b_role: str
) -> None:
    roster = [(e["name"], e["spec"], e["role"]) for e in _sheet(hub, world)["roster"] if e["confirmed"]]
    assert roster == [(a, a_spec, a_role), (b, b_spec, b_role)]


@then(parsers.parse('"{name}" is on the roster as not confirmed yet'))
def pending_on_roster(hub: Hub, world: dict[str, Any], name: str) -> None:
    pending = [(e["name"], e["spec"]) for e in _sheet(hub, world)["roster"] if not e["confirmed"]]
    assert pending == [(name, "mage-frost")]
    assert world["import"]["skipped"] == []


@then(parsers.parse('"{who}" is still on "{group}"'))
def still_on(hub: Hub, world: dict[str, Any], who: str, group: str) -> None:
    assert [r["who"] for r in _sheet(hub, world)["groups"][group]["rows"]] == [who]


def _raider(hub: Hub, day: str) -> str:
    return hub.login(hub.user((day, "raider")))


@then("a Wednesday raider sees no sheets and may not change them")
def raider_sees_none(hub: Hub, world: dict[str, Any]) -> None:
    sid = _raider(hub, "wed")
    r = hub.get("/api/days/wed/assignments", sid)
    assert r.status_code == 200, r.text
    assert r.json() == {"raid_day": "wed", "can_edit": False, "sheets": []}
    assert _save(hub, sid, world["sheet"], shared=True).status_code == 403


@when("the Wednesday officer shares the sheet")
def shares(hub: Hub, world: dict[str, Any]) -> None:
    r = _save(hub, world["officer"], world["sheet"], shared=True)
    assert r.status_code == 200, r.text


@then(parsers.parse('a Wednesday raider sees sheet "{title}"'))
def raider_sees(hub: Hub, title: str) -> None:
    assert [s["title"] for s in _sheets(hub, _raider(hub, "wed"))] == [title]


@then("a Sunday raider is refused Wednesday's sheets")
def sunday_raider_refused(hub: Hub) -> None:
    assert hub.get("/api/days/wed/assignments", _raider(hub, "sun")).status_code == 403


def _every_change(hub: Hub, world: dict[str, Any], sid: str) -> list[int]:
    path = f"/api/days/wed/assignments/{world['sheet']['id']}"
    return [
        hub.post("/api/days/wed/assignments", sid, {"title": "Mine"}).status_code,
        _save(hub, sid, world["sheet"], groups={"kicks": _one("Intruder")}).status_code,
        hub.post(f"{path}/roster", sid, {"slots": []}).status_code,
        hub.get(f"{path}/image.png", sid).status_code,
        hub.delete(path, sid).status_code,
    ]


@when("a Sunday officer tries every change to the sheet")
def sunday_officer_tries(hub: Hub, world: dict[str, Any]) -> None:
    world["statuses"] = _every_change(hub, world, hub.login(hub.user(("sun", "officer"))))


@then("every change is refused as forbidden")
def all_forbidden(world: dict[str, Any]) -> None:
    assert world["statuses"] == [403] * 5


@then("a Wednesday raider's every change is refused as forbidden")
def raider_forbidden(hub: Hub, world: dict[str, Any]) -> None:
    assert _every_change(hub, world, _raider(hub, "wed")) == [403] * 5


@then(parsers.parse('the sheet still holds only "{who}" on "{group}"'))
def still_holds(hub: Hub, world: dict[str, Any], who: str, group: str) -> None:
    [sheet] = _sheets(hub, world["officer"])
    assert sheet["groups"] == {group: _one(who)}


@when(parsers.parse('another Wednesday officer saves "{who}" on "{group}" first'))
def other_saves_first(hub: Hub, world: dict[str, Any], who: str, group: str) -> None:
    r = _save(hub, hub.login(hub.user(("wed", "officer"))), world["sheet"], groups={group: _one(who)})
    assert r.status_code == 200, r.text


@when(parsers.parse('the Wednesday officer saves "{who}" on "{group}" from the sheet as they opened it'))
def saves_stale(hub: Hub, world: dict[str, Any], who: str, group: str) -> None:
    world["last"] = _save(hub, world["officer"], world["sheet"], groups={group: _one(who)})


@then("the save is refused as a conflict")
def conflict(world: dict[str, Any]) -> None:
    assert world["last"].status_code == 409, world["last"].text
    assert "Reload" in world["last"].json()["detail"]


def _bot_picture(hub: Hub, world: dict[str, Any], user_id: int) -> httpx.Response:
    headers = {**BOT, "x-toads-acting-member": str(user_id)}
    return hub.client.get(f"/api/days/wed/assignments/{world['sheet']['id']}/image.png", headers=headers)


@when("the Toad Bot asks for the sheet's picture for the Wednesday officer")
def bot_asks(hub: Hub, world: dict[str, Any]) -> None:
    world["picture"] = _bot_picture(hub, world, world["officer_user"].user_id)


@then("it gets a PNG picture")
def png(world: dict[str, Any]) -> None:
    r = world["picture"]
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "image/png"
    assert r.content.startswith(b"\x89PNG\r\n\x1a\n")


@then("the Toad Bot asking for a Wednesday raider is refused as forbidden")
def bot_raider_refused(hub: Hub, world: dict[str, Any]) -> None:
    assert _bot_picture(hub, world, hub.user(("wed", "raider")).user_id).status_code == 403


@given("the night's officer section", target_fixture="night_page")
def night_page() -> str:
    return (WEB / "routes/officers/nights/[day]/+page.svelte").read_text(encoding="utf-8")


@then("it links to the night's assignments")
def links_assignments(night_page: str) -> None:
    assert 'href="{base}/officers/nights/{day}/assignments/"' in night_page
    editor = (WEB / "routes/officers/nights/[day]/assignments/+page.svelte").read_text(encoding="utf-8")
    assert "<AssignmentsEditor {backend} {day}" in editor


@then("the Raid page shows the night's assignments")
def raid_page_shows() -> None:
    raid = (WEB / "routes/raid/+page.svelte").read_text(encoding="utf-8")
    assert "<NightAssignments {day} {name} {officer} />" in raid
