"""AssignmentRepository over hub-db. Every change is an officer's action, so each is written to the audit log in the
same transaction."""

from __future__ import annotations

from datetime import UTC, datetime

from hub_db import AssignmentSheet
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from toads_api import audit
from toads_api.assignments.repository import (
    Roster,
    Sheet,
    SheetBody,
    StaleRevision,
    body_json,
    body_of,
    roster_json,
    roster_of,
)


def _sheet(row: AssignmentSheet) -> Sheet:
    return Sheet(
        id=row.id,
        raid_day=row.raid_day_id,
        title=row.title,
        shared=row.shared,
        body=body_of(row.body),
        roster=Roster(roster_of(row.roster), row.roster_source, row.roster_imported_at),
        revision=row.revision,
        updated_by=row.updated_by,
        updated_at=row.updated_at,
    )


def _target(sheet_id: int) -> str:
    return f"assignment_sheet:{sheet_id}"


class SqlAssignmentRepository:
    def __init__(self, db: sessionmaker[Session]) -> None:
        self._db = db

    def sheets(self, raid_day: str) -> list[Sheet]:
        query = (
            select(AssignmentSheet).where(AssignmentSheet.raid_day_id == raid_day).order_by(AssignmentSheet.id.desc())
        )
        with self._db() as db:
            return [_sheet(r) for r in db.scalars(query)]

    def _row(self, db: Session, raid_day: str, sheet_id: int) -> AssignmentSheet | None:
        row = db.get(AssignmentSheet, sheet_id)
        return row if row is not None and row.raid_day_id == raid_day else None

    def sheet(self, raid_day: str, sheet_id: int) -> Sheet | None:
        with self._db() as db:
            row = self._row(db, raid_day, sheet_id)
            return None if row is None else _sheet(row)

    def add(self, raid_day: str, title: str, body: SheetBody, roster: Roster, by: int, limit: int) -> Sheet | None:
        count = select(func.count()).where(AssignmentSheet.raid_day_id == raid_day)
        with self._db.begin() as db:
            if (db.scalar(count) or 0) >= limit:
                return None
            row = AssignmentSheet(
                raid_day_id=raid_day,
                title=title,
                shared=False,
                body=body_json(body),
                roster=roster_json(roster.entries),
                roster_source=roster.source,
                roster_imported_at=roster.imported_at,
                revision=1,
                created_by=by,
                updated_by=by,
            )
            db.add(row)
            db.flush()
            audit.record(db, actor=by, action="assignments.add", target=_target(row.id), raid_day=raid_day)
            return _sheet(row)

    def save(
        self, raid_day: str, sheet_id: int, revision: int, title: str, shared: bool, body: SheetBody, by: int
    ) -> Sheet | None:
        with self._db.begin() as db:
            if self._row(db, raid_day, sheet_id) is None:
                return None
            # One statement checks the revision and bumps it, so two officers saving at once cannot both land.
            done = db.execute(
                update(AssignmentSheet)
                .where(AssignmentSheet.id == sheet_id, AssignmentSheet.revision == revision)
                .values(
                    title=title,
                    shared=shared,
                    body=body_json(body),
                    revision=revision + 1,
                    updated_by=by,
                    updated_at=datetime.now(UTC),
                )
                .execution_options(synchronize_session=False)
            )
            if done.rowcount != 1:  # type: ignore[attr-defined]
                raise StaleRevision
            audit.record(
                db,
                actor=by,
                action="assignments.save",
                target=_target(sheet_id),
                raid_day=raid_day,
                detail="shared" if shared else "officers only",
            )
        return self.sheet(raid_day, sheet_id)

    def set_roster(self, raid_day: str, sheet_id: int, roster: Roster, by: int) -> Sheet | None:
        with self._db.begin() as db:
            row = self._row(db, raid_day, sheet_id)
            if row is None:
                return None
            row.roster = roster_json(roster.entries)
            row.roster_source = roster.source
            row.roster_imported_at = roster.imported_at
            row.updated_by = by
            row.updated_at = datetime.now(UTC)
            audit.record(
                db,
                actor=by,
                action="assignments.roster",
                target=_target(sheet_id),
                raid_day=raid_day,
                detail=f"{len(roster.entries)} from {roster.source}",
            )
            db.flush()
            return _sheet(row)

    def remove(self, raid_day: str, sheet_id: int, by: int) -> bool:
        with self._db.begin() as db:
            row = self._row(db, raid_day, sheet_id)
            if row is None:
                return False
            audit.record(db, actor=by, action="assignments.remove", target=_target(sheet_id), raid_day=raid_day)
            db.delete(row)
            return True
