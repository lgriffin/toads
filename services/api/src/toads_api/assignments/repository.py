"""Where assignment sheets live. AssignmentService only talks to the AssignmentRepository protocol; the hub-db backed
implementation is `sql.SqlAssignmentRepository`."""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, Protocol


@dataclass(frozen=True)
class Row:
    """One line of a group: a person, what they are given (a judgement, a tank, a target) and a raid marker."""

    who: str
    to: str = ""
    marker: str = ""


@dataclass(frozen=True)
class GroupBody:
    rows: tuple[Row, ...] = ()
    # The officers' free-form words for the group: anything its rows do not say.
    notes: str = ""


@dataclass(frozen=True)
class SheetBody:
    notes: str = ""
    groups: dict[str, GroupBody] = field(default_factory=dict)


@dataclass(frozen=True)
class RosterEntry:
    """One Raid-Helper sign-up: the name they signed up as, and the class, spec and role it read as."""

    name: str
    wow_class: str
    spec: str
    role: str
    # False while their Raid-Helper sign-up is not confirmed yet (tentative, late, queued or an unconfirmed seat).
    confirmed: bool = True


@dataclass(frozen=True)
class Roster:
    entries: tuple[RosterEntry, ...] = ()
    # "raid-helper", or "" before any import.
    source: str = ""
    imported_at: datetime | None = None


@dataclass(frozen=True)
class Sheet:
    id: int
    raid_day: str
    title: str
    shared: bool
    body: SheetBody
    roster: Roster
    revision: int
    updated_by: int | None
    updated_at: datetime


class StaleRevision(Exception):
    """Another officer saved the sheet since this one loaded it."""


def body_json(body: SheetBody) -> str:
    groups = {
        gid: {"rows": [{"who": r.who, "to": r.to, "marker": r.marker} for r in g.rows], "notes": g.notes}
        for gid, g in body.groups.items()
    }
    return json.dumps({"notes": body.notes, "groups": groups}, separators=(",", ":"))


def _text(raw: Any, key: str) -> str:
    value = raw.get(key, "") if isinstance(raw, dict) else ""
    return value if isinstance(value, str) else ""


def body_of(text: str) -> SheetBody:
    """A stored body; anything unreadable reads as empty rather than failing the page."""
    try:
        raw = json.loads(text or "{}")
    except ValueError:
        return SheetBody()
    if not isinstance(raw, dict):
        return SheetBody()
    groups_raw = raw.get("groups")
    groups: dict[str, GroupBody] = {}
    for gid, g in (groups_raw if isinstance(groups_raw, dict) else {}).items():
        rows_raw = g.get("rows") if isinstance(g, dict) else None
        rows = tuple(
            Row(_text(r, "who"), _text(r, "to"), _text(r, "marker"))
            for r in (rows_raw if isinstance(rows_raw, list) else [])
            if isinstance(r, dict)
        )
        groups[str(gid)] = GroupBody(rows, _text(g, "notes"))
    return SheetBody(_text(raw, "notes"), groups)


def roster_json(entries: tuple[RosterEntry, ...]) -> str:
    return json.dumps(
        [
            {"name": e.name, "wow_class": e.wow_class, "spec": e.spec, "role": e.role}
            | ({} if e.confirmed else {"confirmed": False})
            for e in entries
        ],
        separators=(",", ":"),
    )


def roster_of(text: str) -> tuple[RosterEntry, ...]:
    try:
        raw = json.loads(text or "[]")
    except ValueError:
        return ()
    if not isinstance(raw, list):
        return ()
    return tuple(
        RosterEntry(
            _text(e, "name"), _text(e, "wow_class"), _text(e, "spec"), _text(e, "role"), e.get("confirmed") is not False
        )
        for e in raw
        if isinstance(e, dict)
    )


class AssignmentRepository(Protocol):
    def sheets(self, raid_day: str) -> list[Sheet]:
        """The night's sheets, newest first."""
        ...

    def sheet(self, raid_day: str, sheet_id: int) -> Sheet | None: ...

    def add(self, raid_day: str, title: str, body: SheetBody, roster: Roster, by: int, limit: int) -> Sheet | None:
        """A new sheet, unless the night already holds `limit`; None when it does."""
        ...

    def save(
        self, raid_day: str, sheet_id: int, revision: int, title: str, shared: bool, body: SheetBody, by: int
    ) -> Sheet | None:
        """Rewrite the sheet if it is still at `revision` (raises StaleRevision if not); None when there is no such
        sheet on the night."""
        ...

    def set_roster(self, raid_day: str, sheet_id: int, roster: Roster, by: int) -> Sheet | None: ...

    def remove(self, raid_day: str, sheet_id: int, by: int) -> bool: ...


@dataclass
class InMemoryAssignmentRepository:
    """For service tests."""

    rows: list[Sheet] = field(default_factory=list)
    next_id: int = 1

    def sheets(self, raid_day: str) -> list[Sheet]:
        return sorted((s for s in self.rows if s.raid_day == raid_day), key=lambda s: -s.id)

    def sheet(self, raid_day: str, sheet_id: int) -> Sheet | None:
        return next((s for s in self.rows if (s.raid_day, s.id) == (raid_day, sheet_id)), None)

    def add(self, raid_day: str, title: str, body: SheetBody, roster: Roster, by: int, limit: int) -> Sheet | None:
        if len(self.sheets(raid_day)) >= limit:
            return None
        sheet = Sheet(self.next_id, raid_day, title, False, body, roster, 1, by, datetime.now(UTC))
        self.next_id += 1
        self.rows.append(sheet)
        return sheet

    def _put(self, old: Sheet, new: Sheet) -> Sheet:
        self.rows = [new if s is old else s for s in self.rows]
        return new

    def save(
        self, raid_day: str, sheet_id: int, revision: int, title: str, shared: bool, body: SheetBody, by: int
    ) -> Sheet | None:
        old = self.sheet(raid_day, sheet_id)
        if old is None:
            return None
        if old.revision != revision:
            raise StaleRevision
        new = replace(
            old,
            title=title,
            shared=shared,
            body=body,
            revision=old.revision + 1,
            updated_by=by,
            updated_at=datetime.now(UTC),
        )
        return self._put(old, new)

    def set_roster(self, raid_day: str, sheet_id: int, roster: Roster, by: int) -> Sheet | None:
        old = self.sheet(raid_day, sheet_id)
        if old is None:
            return None
        return self._put(old, replace(old, roster=roster, updated_by=by, updated_at=datetime.now(UTC)))

    def remove(self, raid_day: str, sheet_id: int, by: int) -> bool:
        before = len(self.rows)
        self.rows = [s for s in self.rows if (s.raid_day, s.id) != (raid_day, sheet_id)]
        return len(self.rows) < before
