"""CraftRepository over hub-db. A member's list is their own to change, so nothing here goes on the audit log."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime

from hub_db import MemberCraft
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from toads_api.crafts.repository import CraftRecord


def _record(row: MemberCraft) -> CraftRecord:
    added = row.added_at if row.added_at.tzinfo else row.added_at.replace(tzinfo=UTC)
    return CraftRecord(row.member_id, row.item_id, row.item_name, row.profession, row.note, added)


class SqlCraftRepository:
    def __init__(self, db: sessionmaker[Session]) -> None:
        self._db = db

    def crafts(self, member_ids: Iterable[int] | None = None) -> list[CraftRecord]:
        query = select(MemberCraft).order_by(MemberCraft.member_id, MemberCraft.item_name, MemberCraft.item_id)
        if member_ids is not None:
            query = query.where(MemberCraft.member_id.in_(list(member_ids)))
        with self._db() as db:
            return [_record(r) for r in db.scalars(query)]

    def put(self, record: CraftRecord) -> CraftRecord:
        try:
            return self._put(record)
        except IntegrityError:
            # The same member added the same item twice at once; the row exists now, so this write updates it.
            return self._put(record)

    def _put(self, record: CraftRecord) -> CraftRecord:
        with self._db.begin() as db:
            row = db.get(MemberCraft, (record.member_id, record.item_id))
            if row is None:
                row = MemberCraft(
                    member_id=record.member_id,
                    item_id=record.item_id,
                    item_name=record.item_name,
                    added_at=datetime.now(UTC),
                )
                db.add(row)
            row.profession, row.note = record.profession, record.note
            db.flush()
            return _record(row)

    def remove(self, member_id: int, item_id: int) -> bool:
        with self._db.begin() as db:
            gone = db.execute(
                delete(MemberCraft).where(MemberCraft.member_id == member_id, MemberCraft.item_id == item_id)
            )
            return bool(getattr(gone, "rowcount", 0))
