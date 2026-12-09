"""Raid assignment sheets (docs/assignments.md): the rules in AssignmentService, the stored JSON, the sheet's picture
and the catalogue the web app shares. The main journeys are the REQ-HUB-ASSIGN scenarios
(tests/step_defs/test_hub_assign.py)."""

from __future__ import annotations

import io
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from PIL import Image
from toads_api.assignments import image
from toads_api.assignments.catalog import GROUPS, MARKERS, SECTIONS
from toads_api.assignments.repository import (
    GroupBody,
    InMemoryAssignmentRepository,
    Roster,
    RosterEntry,
    Row,
    Sheet,
    SheetBody,
    body_json,
    body_of,
    roster_json,
    roster_of,
)
from toads_api.assignments.service import (
    GROUP_NOTES_LIMIT,
    NOTES_LIMIT,
    ROWS_LIMIT,
    SHEET_LIMIT,
    TITLE_LIMIT,
    WHO_LIMIT,
    AssignmentError,
    AssignmentService,
    GroupIn,
)
from toads_api.comps.raid_helper import Signup

from conftest import Hub

ROOT = Path(__file__).resolve().parents[3]
NOW = datetime(2026, 12, 9, 19, 0, tzinfo=UTC)
NAMES = {1: "Toadmaster"}


def _svc(repo: InMemoryAssignmentRepository | None = None) -> AssignmentService:
    return AssignmentService(
        repo or InMemoryAssignmentRepository(), lambda ids: {i: NAMES[i] for i in ids if i in NAMES}, clock=lambda: NOW
    )


def _refused(status: int, call: Any) -> str:
    with pytest.raises(AssignmentError) as exc:
        call()
    assert exc.value.status == status
    return exc.value.message


def _save(svc: AssignmentService, sheet_id: int, revision: int, **kw: Any) -> Any:
    args: dict[str, Any] = {"title": "Molten Core", "shared": False, "notes": "", "groups": {}, "by": 1}
    return svc.save("wed", sheet_id, revision=revision, **(args | kw))


# ---------------------------------------------------------------- rules


def test_a_sheet_keeps_its_lines_drops_blank_ones_and_leaves_empty_groups_out() -> None:
    svc = _svc()
    sheet = svc.create("wed", "  Molten   Core ", by=1).sheet
    assert sheet.title == "Molten Core"
    view = _save(
        svc,
        sheet.id,
        sheet.revision,
        notes="  Flasks on  ",
        groups={
            "kicks": GroupIn([(" Dagerin ", " boss  adds ", " SKULL "), ("", "", "")], " Casters first "),
            "curses": GroupIn([("", "", "")]),
        },
    )
    assert view.updated_by_name == "Toadmaster"
    assert view.sheet.body == SheetBody(
        "Flasks on", {"kicks": GroupBody((Row("Dagerin", "boss adds", "skull"),), "Casters first")}
    )
    assert view.sheet.revision == 2


def test_a_group_with_only_notes_is_kept() -> None:
    svc = _svc()
    sheet = svc.create("wed", "Trash", by=1).sheet
    view = _save(svc, sheet.id, 1, groups={"crowd_control": GroupIn([], "Sheep the casters")})
    assert view.sheet.body.groups == {"crowd_control": GroupBody((), "Sheep the casters")}


@pytest.mark.parametrize(
    ("groups", "notes", "words"),
    [
        ({"dispels": GroupIn([("Me", "", "")])}, "", "Unknown group"),
        ({"kicks": GroupIn([("", "boss", "")])}, "", "needs a kicker"),
        ({"kicks": GroupIn([("x" * (WHO_LIMIT + 1), "", "")])}, "", "keep names"),
        ({"judgements": GroupIn([("Baedan", "Wisdom", "skull")])}, "", "not a raid marker"),
        ({"kicks": GroupIn([("Dagerin", "", "banana")])}, "", "not a raid marker"),
        ({"kicks": GroupIn([("Dagerin", "", "")] * (ROWS_LIMIT + 1))}, "", f"{ROWS_LIMIT} lines"),
        ({"kicks": GroupIn([], "x" * (GROUP_NOTES_LIMIT + 1))}, "", "notes"),
        ({}, "x" * (NOTES_LIMIT + 1), "sheet's notes"),
    ],
)
def test_lines_the_rules_refuse(groups: dict[str, GroupIn], notes: str, words: str) -> None:
    svc = _svc()
    sheet = svc.create("wed", "Molten Core", by=1).sheet
    assert words in _refused(422, lambda: _save(svc, sheet.id, 1, groups=groups, notes=notes))
    assert svc.sheet("wed", sheet.id).sheet.revision == 1


def test_a_line_of_a_name_only_group_may_not_say_what_it_is_given() -> None:
    from toads_api.assignments import catalog

    catalog.GROUPS["test_only"] = catalog.GroupSpec("test_only", "raid", "Test", "Who", None)
    try:
        svc = _svc()
        sheet = svc.create("wed", "Molten Core", by=1).sheet
        assert "name only" in _refused(
            422, lambda: _save(svc, sheet.id, 1, groups={"test_only": GroupIn([("A", "B", "")])})
        )
    finally:
        del catalog.GROUPS["test_only"]


@pytest.mark.parametrize("title", ["   ", "x" * (TITLE_LIMIT + 1)])
def test_a_sheet_needs_a_title(title: str) -> None:
    _refused(422, lambda: _svc().create("wed", title, by=1))


def test_a_stale_save_is_refused_and_the_newer_one_kept() -> None:
    svc = _svc()
    sheet = svc.create("wed", "Molten Core", by=1).sheet
    _save(svc, sheet.id, 1, groups={"kicks": GroupIn([("Hozx", "", "")])})
    assert "Reload" in _refused(409, lambda: _save(svc, sheet.id, 1, groups={"kicks": GroupIn([("Dagerin", "", "")])}))
    assert svc.sheet("wed", sheet.id).sheet.body.groups["kicks"].rows == (Row("Hozx"),)


def test_sheets_are_kept_apart_by_night_and_shown_to_raiders_once_shared() -> None:
    svc = _svc()
    first = svc.create("wed", "Molten Core", by=1).sheet
    second = svc.create("wed", "Onyxia", by=1).sheet
    svc.create("sun", "Blackwing Lair", by=1)
    assert [v.sheet.title for v in svc.sheets("wed", officer=True)] == ["Onyxia", "Molten Core"]
    assert svc.sheets("wed", officer=False) == []
    _save(svc, first.id, 1, shared=True)
    assert [v.sheet.id for v in svc.sheets("wed", officer=False)] == [first.id]
    _refused(404, lambda: svc.sheet("sun", second.id))
    another_night: dict[str, Any] = {"revision": 2, "title": "x", "shared": False, "notes": "", "groups": {}, "by": 1}
    _refused(404, lambda: svc.save("sun", first.id, **another_night))
    _refused(404, lambda: svc.remove("sun", first.id, 1))
    svc.remove("wed", first.id, 1)
    _refused(404, lambda: svc.remove("wed", first.id, 1))


def test_a_copy_takes_the_groups_notes_and_roster_but_is_not_shared() -> None:
    svc = _svc()
    source = svc.create("wed", "Molten Core", by=1).sheet
    signup = Signup(42, "Rezz", "warrior", "warrior-protection")
    svc.import_roster("wed", source.id, [signup], "raid-helper", 1)
    _save(svc, source.id, 1, shared=True, notes="Flasks", groups={"tanks": GroupIn([("Rezz", "Boss", "skull")])})
    copy = svc.create("wed", "Molten Core again", by=1, copy_of=source.id).sheet
    assert (copy.shared, copy.body.notes, copy.revision) == (False, "Flasks", 1)
    assert copy.body.groups["tanks"].rows == (Row("Rezz", "Boss", "skull"),)
    assert copy.roster.entries == (RosterEntry("Rezz", "warrior", "warrior-protection", "tank"),)
    _refused(404, lambda: svc.create("wed", "Nope", by=1, copy_of=999))


def test_a_roster_import_replaces_the_roster_and_keeps_the_assignments() -> None:
    svc = _svc()
    sheet = svc.create("wed", "Molten Core", by=1).sheet
    _save(svc, sheet.id, 1, groups={"kicks": GroupIn([("Dagerin", "", "")])})
    view = svc.import_roster("wed", sheet.id, [Signup(1, "Baedan", "paladin", "paladin-holy")], "raid-helper", 1)
    assert view.sheet.roster == Roster(
        (RosterEntry("Baedan", "paladin", "paladin-holy", "healer"),), "raid-helper", NOW
    )
    assert view.sheet.body.groups["kicks"].rows == (Row("Dagerin"),)
    assert view.sheet.revision == 2
    _refused(404, lambda: svc.import_roster("wed", 999, [], "raid-helper", 1))


def test_a_night_holds_a_limited_number_of_sheets() -> None:
    svc = _svc()
    for i in range(SHEET_LIMIT):
        svc.create("wed", f"Sheet {i}", by=1)
    assert str(SHEET_LIMIT) in _refused(409, lambda: svc.create("wed", "One more", by=1))
    svc.create("sun", "Another night's", by=1)


# ---------------------------------------------------------------- stored JSON


def test_bodies_and_rosters_round_trip_and_unreadable_ones_read_as_empty() -> None:
    body = SheetBody("Notes", {"kicks": GroupBody((Row("A", "B", "skull"),), "n")})
    assert body_of(body_json(body)) == body
    roster = (
        RosterEntry("Rezz", "warrior", "warrior-protection", "tank"),
        RosterEntry("Maybe", "mage", "mage-frost", "ranged", confirmed=False),
    )
    assert roster_of(roster_json(roster)) == roster
    for broken in ("", "{", "[]", '{"groups": [1]}'):
        assert body_of(broken).groups == {}
    assert body_of('{"groups": {"kicks": {"rows": [{"who": 3}, 5], "notes": 7}}}').groups == {
        "kicks": GroupBody((Row(""),), "")
    }
    for broken in ("", "{", "{}", "[1]"):
        assert all(e.name == "" for e in roster_of(broken))


# ---------------------------------------------------------------- the picture


def _sheet(groups: dict[str, GroupBody], notes: str = "", roster: tuple[RosterEntry, ...] = ()) -> Sheet:
    return Sheet(7, "wed", "Molten Core", True, SheetBody(notes, groups), Roster(roster), 1, None, NOW)


def test_the_picture_draws_every_group_and_marker() -> None:
    groups = {
        gid: GroupBody(
            tuple(
                Row(f"Name{i}", "Someone with a very long name indeed" if g.to else "", m)
                for i, m in enumerate(MARKERS)
                if g.marker or i == 0
            ),
            "Notes that run on long enough to wrap onto a second line in the picture.\nAnd a line of their own.",
        )
        for gid, g in GROUPS.items()
    }
    roster = (RosterEntry("Name0", "mage", "mage-fire", "ranged"),)
    png = image.render(_sheet(groups, "Flasks on. " * 30, roster), "Wednesday")
    picture = Image.open(io.BytesIO(png))
    assert picture.format == "PNG"
    assert picture.width == image.WIDTH
    assert picture.height > 900


def test_an_empty_sheet_still_draws() -> None:
    picture = Image.open(io.BytesIO(image.render(_sheet({}), "Wednesday")))
    assert picture.size[0] == image.WIDTH


def test_wrap_keeps_lines_inside_the_width_and_breaks_long_words() -> None:
    word = "Supercalifragilisticexpialidocious" * 4
    lines = image.wrap("a " * 200 + word, 200, image.BODY)
    assert all(image.BODY.getlength(line) <= 200 for line in lines)
    assert "".join(lines).endswith(word)
    assert image.wrap("", 100, image.BODY) == [""]
    capped = image.wrap("\n".join(f"line {i}" for i in range(30)), 200, image.BODY, 5)
    assert capped[:4] == ["line 0", "line 1", "line 2", "line 3"]
    assert capped[4] == "line 4 …"
    assert len(image.wrap("x\ny", 200, image.BODY, 5)) == 2


def test_long_notes_cannot_make_the_picture_run_on() -> None:
    notes = "\n".join("A line of notes" for _ in range(500))
    groups = {"kicks": GroupBody((Row("Rogue", "Boss", "skull"),), notes)}
    short = Image.open(
        io.BytesIO(image.render(_sheet({"kicks": GroupBody((Row("Rogue", "Boss", "skull"),), "x")}), "W"))
    )
    long = Image.open(io.BytesIO(image.render(_sheet(groups, notes), "W")))
    lines = image.GROUP_NOTE_LINES + image.SHEET_NOTE_LINES
    assert long.height - short.height <= lines * image.LINE


def test_an_unknown_marker_draws_nothing() -> None:
    picture = Image.new("RGB", (20, 20), image.BACKGROUND)
    from PIL import ImageDraw

    image.draw_marker(ImageDraw.Draw(picture), "banana", 0, 0)
    assert picture.getcolors() == [(400, image.BACKGROUND)]


# ---------------------------------------------------------------- the web app's copy


def test_catalogue_matches_the_web_app() -> None:
    ts = (ROOT / "apps/web/src/lib/assignments.ts").read_text(encoding="utf-8")
    assert re.findall(r"\{ id: '([a-z]+)', name: '([^']+)' \}", ts) == [*SECTIONS.items(), *MARKERS.items()]
    web = re.findall(r"g\('([a-z_]+)', '([a-z]+)', '([^']+)', '([^']+)', (?:'([^']+)'|null), (true|false)", ts)
    assert web == [(g.id, g.section, g.name, g.who, g.to or "", str(g.marker).lower()) for g in GROUPS.values()]
    for name, value in (("TITLE_LIMIT", TITLE_LIMIT), ("ROWS_LIMIT", ROWS_LIMIT), ("WHO_LIMIT", WHO_LIMIT)):
        assert f"export const {name} = {value};" in ts


# ---------------------------------------------------------------- routes


def test_routes_refuse_what_the_rules_refuse(hub: Hub) -> None:
    sid = hub.login(hub.user(("wed", "officer")))
    assert hub.post("/api/days/wed/assignments", sid, {"title": "   "}).status_code == 422
    sheet = hub.post("/api/days/wed/assignments", sid, {"title": "Molten Core"}).json()
    assert hub.post("/api/days/wed/assignments", sid, {"title": "x", "copy_of": 999}).status_code == 404
    body = {"revision": 1, "title": "Molten Core", "groups": {"dispels": {"rows": [{"who": "Me"}]}}}
    assert hub.put(f"/api/days/wed/assignments/{sheet['id']}", sid, body).status_code == 422
    assert hub.put("/api/days/wed/assignments/999", sid, body | {"groups": {}}).status_code == 404
    assert hub.post(f"/api/days/wed/assignments/{sheet['id']}/roster", sid, {"nope": 1}).status_code == 422
    assert hub.post("/api/days/wed/assignments/999/roster", sid, {"slots": []}).status_code == 404
    assert hub.get("/api/days/wed/assignments/999/image.png", sid).status_code == 404
    assert hub.delete("/api/days/wed/assignments/999", sid).status_code == 404
    assert hub.delete(f"/api/days/wed/assignments/{sheet['id']}", sid).status_code == 204
    r = hub.get("/api/days/wed/assignments", sid)
    assert r.json() == {"raid_day": "wed", "can_edit": True, "sheets": []}


def test_a_global_officer_edits_any_night(hub: Hub) -> None:
    sid = hub.login(hub.user(("global", "officer")))
    r = hub.post("/api/days/sun/assignments", sid, {"title": "Blackwing Lair"})
    assert r.status_code == 201, r.text
    assert hub.get("/api/days/sun/assignments", sid).json()["can_edit"] is True


def test_the_toad_bot_may_only_list_draw_and_load_rosters(hub: Hub) -> None:
    officer = hub.user(("wed", "officer"))
    sid = hub.login(officer)
    sheet = hub.post("/api/days/wed/assignments", sid, {"title": "Molten Core"}).json()
    bot = {"authorization": "Bearer test-service-token", "x-toads-acting-member": str(officer.user_id)}
    base = "/api/days/wed/assignments"
    listed = hub.client.get(base, headers=bot)
    assert listed.status_code == 200
    assert listed.headers["cache-control"] == "no-store"
    assert hub.client.get(f"{base}/{sheet['id']}/image.png", headers=bot).status_code == 200
    assert hub.client.post(f"{base}/{sheet['id']}/roster", headers=bot, json={"slots": []}).status_code != 401
    assert hub.client.post(base, headers=bot, json={"title": "Mine now"}).status_code == 401
    body = {"revision": sheet["revision"], "title": "Mine now"}
    assert hub.client.put(f"{base}/{sheet['id']}", headers=bot, json=body).status_code == 401
    assert hub.client.delete(f"{base}/{sheet['id']}", headers=bot).status_code == 401
