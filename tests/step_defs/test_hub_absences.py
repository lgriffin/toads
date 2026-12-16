"""REQ-HUB-ABSENCE-*: absences members report for the raid nights they will miss (docs/absences.md).

Thin steps over the `hub` fixture (root conftest.py): the real API wired to the fake Discord server.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from hub_db import MemberAbsence
from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy import select

from conftest import GUILD_ID, Hub

FEATURES = Path(__file__).resolve().parents[1] / "features"
scenarios(str(FEATURES / "hub_absence.feature"))

DAY_IDS = {"Wednesday": "wed", "Sunday": "sun"}


@pytest.fixture
def people() -> dict[str, Any]:
    return {}


@given(parsers.parse('today is "{today}"'))
def today_is(hub: Hub, today: str) -> None:
    hub.now = datetime.combine(date.fromisoformat(today), datetime.min.time(), UTC).replace(hour=12).timestamp()


@given(parsers.parse('a Wednesday raider "{nick}"'))
def a_raider(hub: Hub, people: dict[str, Any], nick: str) -> None:
    user = hub.user(("wed", "raider"), nick=nick)
    people.setdefault("users", {})[nick] = user.user_id
    people["raider"] = hub.login(user)


@given(parsers.parse("a {day} officer"))
def a_day_officer(hub: Hub, people: dict[str, Any], day: str) -> None:
    if day == "global":
        people["global"] = hub.login(hub.user(("global", "officer")))
    else:
        people[day] = hub.login(hub.user((DAY_IDS[day], "officer")))


def _report(hub: Hub, people: dict[str, Any], day: str, first: str, last: str, note: str = "Away") -> Any:
    body = {"first_date": first, "last_date": last, "note": note}
    r = hub.post(f"/api/days/{DAY_IDS[day]}/absences", people["raider"], body)
    people["last"] = r
    return r


@given(parsers.parse('the raider reports an absence from {day} from "{first}" to "{last}" saying "{note}"'))
@when(parsers.parse('the raider reports an absence from {day} from "{first}" to "{last}" saying "{note}"'))
def raider_reports(hub: Hub, people: dict[str, Any], day: str, first: str, last: str, note: str) -> None:
    r = _report(hub, people, day, first, last, note)
    if r.status_code == 201:
        people["absence"] = r.json()["id"]


@then(parsers.parse('the raider\'s absences cover the nights "{nights}"'))
def raider_nights(hub: Hub, people: dict[str, Any], nights: str) -> None:
    mine = hub.get("/api/me/absences", people["raider"]).json()
    assert [n for a in mine for n in a["nights"]] == nights.split(", ")


def _team(hub: Hub, sid: str, day: str = "wed") -> Any:
    return hub.get(f"/api/days/{day}/absences", sid)


def _away(hub: Hub, sid: str, night: str) -> list[dict[str, Any]]:
    nights = {n["date"]: n["absent"] for n in _team(hub, sid).json()["nights"]}
    away: list[dict[str, Any]] = nights[night]
    return away


@then(parsers.parse('the Wednesday officer sees "{name}" away on "{first}" and "{second}" saying "{note}"'))
def officer_sees(hub: Hub, people: dict[str, Any], name: str, first: str, second: str, note: str) -> None:
    for night in (first, second):
        assert [(a["member_name"], a["note"]) for a in _away(hub, people["Wednesday"], night)] == [(name, note)]


@then(parsers.parse('the Wednesday officer sees nobody away on "{night}"'))
def officer_sees_nobody(hub: Hub, people: dict[str, Any], night: str) -> None:
    assert _away(hub, people["Wednesday"], night) == []


@then("the request is refused as forbidden")
def refused_forbidden(people: dict[str, Any]) -> None:
    assert people["last"].status_code == 403


@then("no absence is stored")
def none_stored(hub: Hub) -> None:
    with hub.db() as db:
        assert db.scalars(select(MemberAbsence)).all() == []


@then("the raider is refused Wednesday's absences")
def raider_refused(hub: Hub, people: dict[str, Any]) -> None:
    assert _team(hub, people["raider"]).status_code == 403


@then("the Sunday officer is refused Wednesday's absences")
def sibling_refused(hub: Hub, people: dict[str, Any]) -> None:
    assert _team(hub, people["Sunday"]).status_code == 403
    assert _team(hub, people["Sunday"], "sun").status_code == 200


@then("the global officer sees Wednesday's and Sunday's absences")
def global_sees(hub: Hub, people: dict[str, Any]) -> None:
    assert [_team(hub, people["global"], d).json()["raid_day"] for d in ("wed", "sun")] == ["wed", "sun"]


@then(parsers.parse('reporting {day} from "{first}" to "{last}" is refused as {why}'))
def refused(hub: Hub, people: dict[str, Any], day: str, first: str, last: str, why: str) -> None:
    assert _report(hub, people, day, first, last).status_code == {"invalid": 422, "a conflict": 409}[why]


@then("the Wednesday officer cannot cancel it")
def officer_cannot_cancel(hub: Hub, people: dict[str, Any]) -> None:
    assert hub.delete(f"/api/me/absences/{people['absence']}", people["Wednesday"]).status_code == 404


@when("the raider cancels it")
def raider_cancels(hub: Hub, people: dict[str, Any]) -> None:
    assert hub.delete(f"/api/me/absences/{people['absence']}", people["raider"]).status_code == 204


@then("the raider has no absences")
def raider_has_none(hub: Hub, people: dict[str, Any]) -> None:
    assert hub.get("/api/me/absences", people["raider"]).json() == []


def _change(hub: Hub, sid: str, day: str, absence: int, first: str, last: str, note: str) -> Any:
    body = {"first_date": first, "last_date": last, "note": note}
    return hub.client.put(f"/api/days/{DAY_IDS[day]}/absences/{absence}", headers=hub.as_(sid), json=body)


@when(parsers.parse('the raider changes it to "{first}" to "{last}" saying "{note}"'))
def raider_changes(hub: Hub, people: dict[str, Any], first: str, last: str, note: str) -> None:
    r = _change(hub, people["raider"], "Wednesday", people["absence"], first, last, note)
    assert r.status_code == 200, r.text


@then("the Wednesday officer cannot change it")
def officer_cannot_change(hub: Hub, people: dict[str, Any]) -> None:
    r = _change(hub, people["Wednesday"], "Wednesday", people["absence"], "2026-10-28", "2026-10-28", "Mine now")
    assert r.status_code == 404


@then("changing it without a note is refused as invalid")
def change_needs_note(hub: Hub, people: dict[str, Any]) -> None:
    r = _change(hub, people["raider"], "Wednesday", people["absence"], "2026-10-28", "2026-10-28", "  ")
    assert r.status_code == 422


@then("reporting without a note is refused as invalid")
def report_needs_note(hub: Hub, people: dict[str, Any]) -> None:
    assert _report(hub, people, "Wednesday", "2026-11-11", "2026-11-11", "").status_code == 422


# --- Raid-Helper (REQ-HUB-ABSENCE-007, -008) ------------------------------------------------------------------------

EVENT = "1300000000000000001"


def _event_on(hub: Hub, night: str, event_id: str = EVENT, server: int | None = GUILD_ID) -> str:
    start = datetime.combine(date.fromisoformat(night), datetime.min.time(), UTC).replace(hour=18, minute=30)
    hub.raid_helper.add_event(event_id, start, server)
    return event_id


def _raid_helper(hub: Hub, sid: str, step: str, event: str = EVENT, day: str = "wed") -> Any:
    link = f"https://raid-helper.dev/event/{event}"
    return hub.post(f"/api/days/{day}/absences/raid-helper/{step}", sid, {"event": link})


@given(parsers.parse('a Wednesday raider "{nick}" with an absence on "{night}"'))
def raider_with_absence(hub: Hub, people: dict[str, Any], nick: str, night: str) -> None:
    user = hub.user(("wed", "raider"), nick=nick)
    people.setdefault("users", {})[nick] = user.user_id
    body = {"first_date": night, "last_date": night, "note": "Away"}
    assert hub.post("/api/days/wed/absences", hub.login(user), body).status_code == 201


@given(parsers.parse('a Wednesday raider "{nick}" with no absence'))
def raider_without_absence(hub: Hub, people: dict[str, Any], nick: str) -> None:
    user = hub.user(("wed", "raider"), nick=nick)
    people.setdefault("users", {})[nick] = user.user_id
    hub.login(user)


@given(parsers.parse('a Raid-Helper event on "{night}" where Ribbit is signed up as "{ribbit}" and Croak as "{croak}"'))
def event_with_signups(hub: Hub, people: dict[str, Any], night: str, ribbit: str, croak: str) -> None:
    _event_on(hub, night)
    hub.raid_helper.sign_up(EVENT, people["users"]["Ribbit"], ribbit)
    hub.raid_helper.sign_up(EVENT, people["users"]["Croak"], croak)


@when("the Wednesday officer checks the event")
def officer_checks(hub: Hub, people: dict[str, Any]) -> None:
    r = _raid_helper(hub, people["Wednesday"], "plan")
    assert r.status_code == 200, r.text
    people["plan"] = r.json()


@then(parsers.parse('the check plans to add "{added}" and leave "{left}" as "{was}"'))
def check_plans(people: dict[str, Any], added: str, left: str, was: str) -> None:
    plan = people["plan"]
    assert (plan["event_id"], plan["night"]) == (EVENT, "2026-10-21")
    assert [(s["member_name"], s["action"], s["current_class"], s["outcome"]) for s in plan["sign_offs"]] == [
        (added, "add", "", "planned"),
        (left, "signed_up", was, "unchanged"),
    ]


@then("Raid-Helper has not been changed")
def raid_helper_unchanged(hub: Hub) -> None:
    assert hub.raid_helper.calls == []


@when("the Wednesday officer sends the absences to the event")
def officer_sends(hub: Hub, people: dict[str, Any]) -> None:
    r = _raid_helper(hub, people["Wednesday"], "send")
    assert r.status_code == 200, r.text
    people["sent"] = r.json()


@then(parsers.parse('Raid-Helper shows Hopscotch as "{absent}", Ribbit as "{ribbit}" and Croak as "{croak}"'))
def raid_helper_shows(hub: Hub, people: dict[str, Any], absent: str, ribbit: str, croak: str) -> None:
    users = people["users"]
    shown = [hub.raid_helper.class_of(EVENT, users[n]) for n in ("Hopscotch", "Ribbit", "Croak")]
    assert shown == [absent, ribbit, croak]
    assert [s["outcome"] for s in people["sent"]["sign_offs"]] == ["sent", "unchanged"]


@then("every sign-off is unchanged")
def all_unchanged(people: dict[str, Any]) -> None:
    sign_offs = [(s["action"], s["outcome"]) for s in people["sent"]["sign_offs"]]
    assert sign_offs == [("already", "unchanged"), ("signed_up", "unchanged")]


@then(parsers.parse('sending to an event on "{night}" is refused as invalid'))
def refused_on_date(hub: Hub, people: dict[str, Any], night: str) -> None:
    event = _event_on(hub, night, event_id=f"14{night.replace('-', '')}000000000")
    assert _raid_helper(hub, people["Wednesday"], "send", event).status_code == 422


@then("sending to an event on another Discord server is refused as invalid")
def refused_other_server(hub: Hub, people: dict[str, Any]) -> None:
    event = _event_on(hub, "2026-10-21", event_id="1500000000000000001", server=GUILD_ID + 1)
    assert _raid_helper(hub, people["Wednesday"], "send", event).status_code == 422


@then("sending to an event Raid-Helper does not have is refused as missing")
def refused_missing(hub: Hub, people: dict[str, Any]) -> None:
    assert _raid_helper(hub, people["Wednesday"], "send", "1600000000000000001").status_code == 404
    assert _raid_helper(hub, people["Wednesday"], "plan", "1600000000000000001").status_code == 404


@then("the raider and the Sunday officer are refused Wednesday's sending")
def refused_others(hub: Hub, people: dict[str, Any]) -> None:
    _event_on(hub, "2026-10-21")
    for sid in (people["raider"], people["Sunday"]):
        assert _raid_helper(hub, sid, "send").status_code == 403
        assert hub.get("/api/days/wed/absences/raid-helper", sid).status_code == 403
    assert hub.get("/api/days/wed/absences/raid-helper", people["Wednesday"]).json() == {"configured": True}


@when("Raid-Helper turns down Hopscotch's sign-up")
def turns_down(hub: Hub, people: dict[str, Any]) -> None:
    hub.raid_helper.refuse.add(people["users"]["Hopscotch"])


@then("sending reports Hopscotch's sign-off as failed with Raid-Helper's reason")
def reports_failed(hub: Hub, people: dict[str, Any]) -> None:
    sent = _raid_helper(hub, people["Wednesday"], "send").json()["sign_offs"]
    assert [(s["member_name"], s["outcome"], s["reason"]) for s in sent] == [
        ("Hopscotch", "failed", "Raid-Helper answered 400: Absence is disabled")
    ]


@when("Raid-Helper is not connected")
def not_connected(hub: Hub) -> None:
    hub.services.raid_helper._api = None


@then("sending is refused as not connected")
def refused_not_connected(hub: Hub, people: dict[str, Any]) -> None:
    assert _raid_helper(hub, people["Wednesday"], "send").status_code == 503
    assert hub.get("/api/days/wed/absences/raid-helper", people["Wednesday"]).json() == {"configured": False}


# --- Officers adding an absence for someone (REQ-HUB-ABSENCE-009) -----------------------------------------------------


def _member_id(hub: Hub, sid: str) -> int:
    member: int = hub.get("/api/session", sid).json()["member_id"]
    return member


def _add_for(hub: Hub, sid: str, member: int, night: str, note: str = "Away", day: str = "wed") -> Any:
    body = {"first_date": night, "note": note}
    return hub.post(f"/api/days/{day}/members/{member}/absences", sid, body)


@when(parsers.parse('the Wednesday officer adds an absence for the raider on "{night}" saying "{note}"'))
def officer_adds_for(hub: Hub, people: dict[str, Any], night: str, note: str) -> None:
    r = _add_for(hub, people["Wednesday"], _member_id(hub, people["raider"]), night, note)
    assert r.status_code == 201, r.text
    people["absence"] = r.json()["id"]


@then("the absence is shown as added by the Wednesday officer")
def added_by_officer(hub: Hub, people: dict[str, Any]) -> None:
    officer = hub.get("/api/session", people["Wednesday"]).json()["display_name"]
    assert officer
    assert [a["added_by_name"] for a in hub.get("/api/me/absences", people["raider"]).json()] == [officer]


@then("the raider, the Sunday officer and a member off the team cannot add one for the raider")
def others_cannot_add(hub: Hub, people: dict[str, Any]) -> None:
    raider = _member_id(hub, people["raider"])
    assert _add_for(hub, people["raider"], raider, "2026-10-28").status_code == 403
    assert _add_for(hub, people["Sunday"], raider, "2026-10-28").status_code == 403
    assert _add_for(hub, people["Sunday"], raider, "2026-10-25", day="sun").status_code == 404
    assert _add_for(hub, people["Wednesday"], _member_id(hub, people["Sunday"]), "2026-10-28").status_code == 404
