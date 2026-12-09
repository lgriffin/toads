"""Rules for raid assignment sheets. No RBAC, web framework or storage imports: the routes decide who may call (the
raid night's officers to change a sheet, its raiders to read a shared one) and the repository decides where sheets
live."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime

from toads_api.assignments.catalog import GROUPS, MARKERS
from toads_api.assignments.repository import (
    AssignmentRepository,
    GroupBody,
    Roster,
    RosterEntry,
    Row,
    Sheet,
    SheetBody,
    StaleRevision,
)
from toads_api.comps.catalog import SPECS
from toads_api.comps.raid_helper import Signup

TITLE_LIMIT = 120
# A night's sheets: one per raid or boss it runs, not an archive.
SHEET_LIMIT = 30
ROWS_LIMIT = 40
WHO_LIMIT = 40
TO_LIMIT = 60
GROUP_NOTES_LIMIT = 1000
NOTES_LIMIT = 2000


class AssignmentError(Exception):
    """A request the rules refuse. `status` is the HTTP code the adapter should answer with."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


@dataclass(frozen=True)
class GroupIn:
    """A group as an officer sends it: its rows, as (who, to, marker), and its notes."""

    rows: list[tuple[str, str, str]]
    notes: str = ""


@dataclass(frozen=True)
class SheetView:
    sheet: Sheet
    # The shown name of the officer who last changed it; None when unknown.
    updated_by_name: str | None


def _line(text: str) -> str:
    return " ".join(text.split())


def _row(group: str, who: str, to: str, marker: str) -> Row | None:
    spec = GROUPS[group]
    who, to, marker = _line(who), _line(to), marker.strip().lower()
    if not who and not to and not marker:
        return None  # a blank line the officer left: dropped, not refused
    name = spec.name
    if not who:
        raise AssignmentError(f"{name}: every line needs a {spec.who.lower()}", status=422)
    if len(who) > WHO_LIMIT or len(to) > TO_LIMIT:
        raise AssignmentError(f"{name}: keep names to {WHO_LIMIT} and the rest to {TO_LIMIT} characters", 422)
    if to and spec.to is None:
        raise AssignmentError(f"{name} lines are a name only", status=422)
    if marker and (not spec.marker or marker not in MARKERS):
        raise AssignmentError(f"{name}: that is not a raid marker this group takes", status=422)
    return Row(who, to, marker)


def _group(group: str, given: GroupIn) -> GroupBody:
    rows = [r for raw in given.rows if (r := _row(group, *raw)) is not None]
    if len(rows) > ROWS_LIMIT:
        raise AssignmentError(f"{GROUPS[group].name}: keep it to {ROWS_LIMIT} lines", status=422)
    notes = given.notes.strip()
    if len(notes) > GROUP_NOTES_LIMIT:
        raise AssignmentError(f"{GROUPS[group].name}: keep the notes to {GROUP_NOTES_LIMIT} characters", 422)
    return GroupBody(tuple(rows), notes)


def checked_body(notes: str, groups: Mapping[str, GroupIn]) -> SheetBody:
    """The sheet's body once every rule holds; empty groups are left out."""
    unknown = sorted(set(groups) - set(GROUPS))
    if unknown:
        raise AssignmentError(f"Unknown group {unknown[0][:32]}", status=422)
    notes = notes.strip()
    if len(notes) > NOTES_LIMIT:
        raise AssignmentError(f"Keep the sheet's notes to {NOTES_LIMIT} characters", status=422)
    kept = {gid: body for gid in GROUPS if gid in groups and ((body := _group(gid, groups[gid])).rows or body.notes)}
    return SheetBody(notes, kept)


def _title(title: str) -> str:
    title = _line(title)
    if not title:
        raise AssignmentError("A sheet needs a title, such as the raid or boss it is for", status=422)
    if len(title) > TITLE_LIMIT:
        raise AssignmentError(f"Keep the title to {TITLE_LIMIT} characters", status=422)
    return title


def roster_from(signups: Iterable[Signup], clock: Callable[[], datetime], source: str) -> Roster:
    """A Raid-Helper import's sign-ups as a sheet's roster, in the export's order."""
    entries = tuple(RosterEntry(s.name, s.wow_class, s.spec, SPECS[s.spec].role.value, s.confirmed) for s in signups)
    return Roster(entries, source, clock())


class AssignmentService:
    def __init__(
        self,
        repo: AssignmentRepository,
        shown_names: Callable[[Iterable[int]], dict[int, str]],
        clock: Callable[[], datetime],
    ) -> None:
        self.repo = repo
        self._shown_names = shown_names
        self._clock = clock

    def _views(self, sheets: list[Sheet]) -> list[SheetView]:
        names = self._shown_names({b for s in sheets if (b := s.updated_by) is not None})
        return [SheetView(s, names.get(s.updated_by) if s.updated_by is not None else None) for s in sheets]

    def _view(self, sheet: Sheet) -> SheetView:
        return self._views([sheet])[0]

    def sheets(self, raid_day: str, *, officer: bool) -> list[SheetView]:
        """The night's sheets, newest first: every one for its officers, only the shared ones for its raiders."""
        return self._views([s for s in self.repo.sheets(raid_day) if officer or s.shared])

    def _get(self, raid_day: str, sheet_id: int) -> Sheet:
        sheet = self.repo.sheet(raid_day, sheet_id)
        if sheet is None:
            raise AssignmentError("No such assignment sheet on this night", status=404)
        return sheet

    def sheet(self, raid_day: str, sheet_id: int) -> SheetView:
        return self._view(self._get(raid_day, sheet_id))

    def create(self, raid_day: str, title: str, by: int, copy_of: int | None = None) -> SheetView:
        """A new sheet, empty or a copy of another of the night's sheets (its groups, notes and roster, not shared)."""
        title = _title(title)
        body, roster = SheetBody(), Roster()
        if copy_of is not None:
            source = self._get(raid_day, copy_of)
            body, roster = source.body, source.roster
        sheet = self.repo.add(raid_day, title, body, roster, by, SHEET_LIMIT)
        if sheet is None:
            raise AssignmentError(f"A night holds {SHEET_LIMIT} sheets; delete an old one first", status=409)
        return self._view(sheet)

    def save(
        self,
        raid_day: str,
        sheet_id: int,
        *,
        revision: int,
        title: str,
        shared: bool,
        notes: str,
        groups: Mapping[str, GroupIn],
        by: int,
    ) -> SheetView:
        body = checked_body(notes, groups)
        try:
            sheet = self.repo.save(raid_day, sheet_id, revision, _title(title), shared, body, by)
        except StaleRevision:
            raise AssignmentError(
                "Another officer saved this sheet after you opened it. Reload to see their changes.", status=409
            ) from None
        if sheet is None:
            raise AssignmentError("No such assignment sheet on this night", status=404)
        return self._view(sheet)

    def import_roster(self, raid_day: str, sheet_id: int, signups: Iterable[Signup], source: str, by: int) -> SheetView:
        """Replace the sheet's roster with a Raid-Helper import's sign-ups. The assignments stay as they are."""
        sheet = self.repo.set_roster(raid_day, sheet_id, roster_from(signups, self._clock, source), by)
        if sheet is None:
            raise AssignmentError("No such assignment sheet on this night", status=404)
        return self._view(sheet)

    def remove(self, raid_day: str, sheet_id: int, by: int) -> None:
        if not self.repo.remove(raid_day, sheet_id, by):
            raise AssignmentError("No such assignment sheet on this night", status=404)
