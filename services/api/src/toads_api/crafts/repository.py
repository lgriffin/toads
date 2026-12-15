"""Where members' craftable items live. CraftService only talks to the CraftRepository protocol; the hub-db backed
implementation is `sql.SqlCraftRepository`."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol


@dataclass(frozen=True)
class CraftRecord:
    member_id: int
    item_id: int
    # The item's name as the catalogue gave it when the member added it.
    item_name: str
    profession: str | None = None
    note: str | None = None
    added_at: datetime = field(default_factory=lambda: datetime.now(UTC))


class CraftRepository(Protocol):
    def crafts(self, member_ids: Iterable[int] | None = None) -> list[CraftRecord]:
        """Every listed item of these members (everyone's when None), by member then item name."""
        ...

    def put(self, record: CraftRecord) -> CraftRecord:
        """Add an item to the member's list, or change its profession and note if it is there already. Keeps the first
        added_at."""
        ...

    def remove(self, member_id: int, item_id: int) -> bool:
        """False when the member did not list the item."""
        ...


@dataclass
class InMemoryCraftRepository:
    """For service tests."""

    rows: dict[tuple[int, int], CraftRecord] = field(default_factory=dict)

    def crafts(self, member_ids: Iterable[int] | None = None) -> list[CraftRecord]:
        wanted = None if member_ids is None else set(member_ids)
        rows = [r for r in self.rows.values() if wanted is None or r.member_id in wanted]
        return sorted(rows, key=lambda r: (r.member_id, r.item_name.casefold(), r.item_id))

    def put(self, record: CraftRecord) -> CraftRecord:
        had = self.rows.get((record.member_id, record.item_id))
        row = (
            record
            if had is None
            else CraftRecord(
                record.member_id, record.item_id, had.item_name, record.profession, record.note, had.added_at
            )
        )
        self.rows[(record.member_id, record.item_id)] = row
        return row

    def remove(self, member_id: int, item_id: int) -> bool:
        return self.rows.pop((member_id, item_id), None) is not None
