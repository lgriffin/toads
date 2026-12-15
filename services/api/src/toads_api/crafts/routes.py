"""Find a crafter (docs/crafters.md). Any signed-in member lists what they can craft and searches everyone's lists.

- GET    /api/me/crafts                 the items the caller says they can craft
- PUT    /api/me/crafts/{item_id}       list an item (or change its profession and note)
- DELETE /api/me/crafts/{item_id}       take it off the list
- GET    /api/crafts/items?q=           search the item catalogue, to pick an item to list
- GET    /api/crafters?q=&profession=   the listed items matching a search, each with who can craft it

The /me routes act on the caller's own member id, taken from the session, never from the request.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

import anyio
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field

from toads_api.crafts.service import NOTE_MAX, CraftError, CraftService, ItemFacts, MyCraft
from toads_api.loot.catalogue import MIN_QUERY, SEARCH_LIMIT, CatalogueItem
from toads_api.rbac import Permission, Principal
from toads_api.rbac.deps import get_services, require

router = APIRouter(tags=["crafts"])


def get_crafts(request: Request) -> CraftService:
    return get_services(request).crafts


Crafts = Annotated[CraftService, Depends(get_crafts)]
SignedIn = Annotated[Principal, Depends(require(Permission.VIEW_GUILD_RAIDS))]
ID = r"^[a-z-]{1,32}$"


class CraftIn(BaseModel):
    profession: str | None = Field(default=None, pattern=ID)
    note: str | None = Field(default=None, max_length=NOTE_MAX * 2)


class ItemOut(BaseModel):
    id: int
    name: str
    # 0 poor ... 5 legendary; -1 when the catalogue no longer knows the item.
    quality: int
    item_level: int


class CatalogueItemOut(ItemOut):
    slot: str
    flavour: str


class MyCraftOut(BaseModel):
    item: ItemOut
    profession: str | None
    note: str | None
    added_at: datetime


class CrafterOut(BaseModel):
    member_id: int
    member_name: str
    profession: str | None
    skill: int | None
    specialisation: str | None
    note: str | None
    guild_crafter: bool


class ItemCraftersOut(BaseModel):
    item: ItemOut
    crafters: list[CrafterOut]


def _item(f: ItemFacts) -> ItemOut:
    return ItemOut(id=f.item_id, name=f.item_name, quality=f.quality, item_level=f.item_level)


def _mine(c: MyCraft) -> MyCraftOut:
    return MyCraftOut(item=_item(c.item), profession=c.profession, note=c.note, added_at=c.added_at)


def _catalogue_item(i: CatalogueItem) -> CatalogueItemOut:
    return CatalogueItemOut(
        id=i.id, name=i.name, quality=i.quality, item_level=i.item_level, slot=i.slot, flavour=i.flavour
    )


def _refused(exc: CraftError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=exc.message)


@router.get("/api/me/crafts")
async def my_crafts(principal: SignedIn, crafts: Crafts) -> list[MyCraftOut]:
    return [_mine(c) for c in await anyio.to_thread.run_sync(crafts.mine, principal.member_id)]


@router.put("/api/me/crafts/{item_id}")
async def list_craft(item_id: int, body: CraftIn, principal: SignedIn, crafts: Crafts) -> MyCraftOut:
    try:
        added = await anyio.to_thread.run_sync(
            lambda: crafts.add(principal.member_id, item_id, body.profession, body.note)
        )
    except CraftError as exc:
        raise _refused(exc) from None
    return _mine(added)


@router.delete("/api/me/crafts/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def unlist_craft(item_id: int, principal: SignedIn, crafts: Crafts) -> Response:
    try:
        await anyio.to_thread.run_sync(crafts.remove, principal.member_id, item_id)
    except CraftError as exc:
        raise _refused(exc) from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/api/crafts/items")
async def search_catalogue(
    principal: SignedIn,
    crafts: Crafts,
    q: Annotated[str, Query(min_length=MIN_QUERY, max_length=80)],
    limit: Annotated[int, Query(ge=1, le=SEARCH_LIMIT)] = SEARCH_LIMIT,
) -> list[CatalogueItemOut]:
    return [_catalogue_item(i) for i in await anyio.to_thread.run_sync(crafts.search_items, q, limit)]


@router.get("/api/crafters")
async def find_crafters(
    principal: SignedIn,
    crafts: Crafts,
    q: Annotated[str, Query(max_length=80)] = "",
    profession: Annotated[str | None, Query(pattern=ID)] = None,
) -> list[ItemCraftersOut]:
    try:
        found = await anyio.to_thread.run_sync(lambda: crafts.find(q, profession))
    except CraftError as exc:
        raise _refused(exc) from None
    return [
        ItemCraftersOut(
            item=_item(f.item),
            crafters=[
                CrafterOut(
                    member_id=c.member_id,
                    member_name=c.member_name,
                    profession=c.profession,
                    skill=c.skill,
                    specialisation=c.specialisation,
                    note=c.note,
                    guild_crafter=c.guild_crafter,
                )
                for c in f.crafters
            ],
        )
        for f in found
    ]


def include_crafts(app: FastAPI) -> None:
    app.include_router(router)
