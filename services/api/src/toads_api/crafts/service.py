"""Rules for find a crafter (docs/crafters.md): each member lists the items they can craft, picked from the item
catalogue, and any member searches those lists by item name or profession to find someone to craft for them. No RBAC,
web framework or storage imports: the routes decide who may call, and the repositories decide where things live."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime

from toads_api.crafts.repository import CraftRecord, CraftRepository
from toads_api.loot.catalogue import MIN_QUERY, CatalogueItem, ItemCatalogue, fold
from toads_api.professions.catalog import PROFESSIONS
from toads_api.professions.repository import ProfessionRecord, ProfessionRepository

NOTE_MAX = 200
# Enough for a main and a few alts' worth of top end recipes; stops a list growing into a copy of the catalogue.
MAX_CRAFTS = 100
# Gathering skills make nothing, so an item cannot be put down to them.
GATHERING = frozenset({"herbalism", "skinning", "fishing"})
CRAFTING = tuple(p for p in PROFESSIONS if p not in GATHERING)


class CraftError(Exception):
    """A request the rules refuse. `status` is the HTTP code the adapter should answer with."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


@dataclass(frozen=True)
class ItemFacts:
    """An item as the catalogue knows it; quality -1 and item level 0 when a newer catalogue no longer has it."""

    item_id: int
    item_name: str
    quality: int
    item_level: int


@dataclass(frozen=True)
class MyCraft:
    item: ItemFacts
    profession: str | None
    note: str | None
    added_at: datetime


@dataclass(frozen=True)
class Crafter:
    """One member who can craft an item, with what they list for the profession on Me."""

    member_id: int
    member_name: str
    profession: str | None
    skill: int | None
    specialisation: str | None
    note: str | None
    # Officers named them the guild's crafter for this profession (docs/professions.md).
    guild_crafter: bool


@dataclass(frozen=True)
class ItemCrafters:
    item: ItemFacts
    crafters: list[Crafter]


def _note(note: str | None) -> str | None:
    if note and "\x00" in note:
        raise CraftError("The note holds a character that cannot be saved", status=422)
    note = " ".join((note or "").split())
    if len(note) > NOTE_MAX:
        raise CraftError(f"Keep the note to {NOTE_MAX} characters", status=422)
    return note or None


def _profession(profession: str | None) -> str | None:
    if not profession:
        return None
    if profession not in PROFESSIONS:
        raise CraftError("Unknown profession", status=422)
    if profession in GATHERING:
        raise CraftError(f"{PROFESSIONS[profession].name} does not craft items", status=422)
    return profession


def _match(name: str, query: str) -> int | None:
    """How well an item name matches a folded query, best first (as the catalogue orders its search), or None."""
    folded = fold(name)
    if not all(w in folded for w in query.split()):
        return None
    return 0 if folded == query else 1 if folded.startswith(query) else 2 if query in folded else 3


class CraftService:
    def __init__(
        self,
        repo: CraftRepository,
        professions: ProfessionRepository,
        catalogue: Callable[[], ItemCatalogue],
        shown_names: Callable[[Iterable[int]], Mapping[int, str]],
    ) -> None:
        self.repo = repo
        self._professions = professions
        self._catalogue = catalogue
        self._names = shown_names

    @property
    def catalogue(self) -> ItemCatalogue:
        return self._catalogue()

    def search_items(self, query: str, limit: int) -> list[CatalogueItem]:
        """The catalogue's items for a member picking what they craft."""
        return self.catalogue.search(query, limit)

    # ---------------------------------------------------------------- a member's own

    def mine(self, member_id: int) -> list[MyCraft]:
        return [
            MyCraft(self._facts(r), r.profession, r.note, r.added_at)
            for r in sorted(self.repo.crafts([member_id]), key=lambda r: (r.item_name.casefold(), r.item_id))
        ]

    def add(self, member_id: int, item_id: int, profession: str | None, note: str | None) -> MyCraft:
        """List an item the member can craft, or change the profession and note of one they list."""
        listed = {r.item_id: r for r in self.repo.crafts([member_id])}
        item = self.catalogue.get(item_id)
        # A listed item can still be changed after a newer catalogue drops it; only a new listing needs it there.
        if item is None and item_id not in listed:
            raise CraftError("That item is not in the item catalogue", status=404)
        if item_id not in listed and len(listed) >= MAX_CRAFTS:
            raise CraftError(f"You can list up to {MAX_CRAFTS} items", status=422)
        name = item.name if item is not None else listed[item_id].item_name
        row = self.repo.put(CraftRecord(member_id, item_id, name, _profession(profession), _note(note)))
        return MyCraft(self._facts(row), row.profession, row.note, row.added_at)

    def remove(self, member_id: int, item_id: int) -> None:
        if not self.repo.remove(member_id, item_id):
            raise CraftError("You do not list that item", status=404)

    # ---------------------------------------------------------------- every member's search

    def find(self, query: str = "", profession: str | None = None) -> list[ItemCrafters]:
        """The listed items whose name holds every word of `query` (every listed item when it is empty), each with the
        members who can craft it. Members the hub no longer knows are left out, and so is an item only they listed.
        Best name match first, then the best quality and highest item level; within an item, the guild's crafters
        first, then the highest skill, then by name."""
        q = " ".join(fold(query).split())
        if q and len(q) < MIN_QUERY:
            raise CraftError(f"Search with at least {MIN_QUERY} letters", status=422)
        rows = [r for r in self.repo.crafts() if not profession or r.profession == profession]
        order: dict[int, int] = {}
        by_item: dict[int, list[CraftRecord]] = defaultdict(list)
        for r in rows:
            # Match the name the page shows: the catalogue's today, or the listed one if the catalogue dropped the item.
            rank = _match(self._name(r), q) if q else 0
            if rank is None:
                continue
            order[r.item_id] = min(rank, order.get(r.item_id, rank))
            by_item[r.item_id].append(r)
        ids = {r.member_id for rs in by_item.values() for r in rs}
        names = self._names(ids)
        held = {(p.member_id, p.profession): p for p in self._professions.professions(ids)}
        named = {(c.member_id, c.profession) for c in self._professions.crafters(ids)}
        found = []
        for records in by_item.values():
            crafters = [self._crafter(r, names[r.member_id], held, named) for r in records if r.member_id in names]
            if crafters:
                crafters.sort(key=lambda c: (not c.guild_crafter, -(c.skill or 0), c.member_name.casefold()))
                found.append(ItemCrafters(self._facts(records[0]), crafters))
        found.sort(key=lambda f: (order[f.item.item_id], -f.item.quality, -f.item.item_level, f.item.item_name))
        return found

    # ---------------------------------------------------------------- helpers

    @staticmethod
    def _crafter(
        r: CraftRecord, name: str, held: Mapping[tuple[int, str], ProfessionRecord], named: set[tuple[int, str]]
    ) -> Crafter:
        listed = held.get((r.member_id, r.profession)) if r.profession else None
        return Crafter(
            r.member_id,
            name,
            r.profession,
            listed.skill if listed else None,
            listed.specialisation if listed else None,
            r.note,
            r.profession is not None and (r.member_id, r.profession) in named,
        )

    def _name(self, r: CraftRecord) -> str:
        item = self.catalogue.get(r.item_id)
        return item.name if item is not None else r.item_name

    def _facts(self, r: CraftRecord) -> ItemFacts:
        item = self.catalogue.get(r.item_id)
        if item is None:
            return ItemFacts(r.item_id, r.item_name, -1, 0)
        return ItemFacts(r.item_id, item.name, item.quality, item.item_level)
