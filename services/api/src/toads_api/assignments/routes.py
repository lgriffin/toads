"""Raid assignments (docs/assignments.md). Every route is scoped to the raid night in its path. That night's officers,
global officers and super admins change its sheets (MANAGE_ASSIGNMENTS); its trials and raiders read the sheets the
officers share (VIEW_ASSIGNMENTS). Another night's officers and raiders get neither.

- GET    /api/days/{day}/assignments                       the night's sheets (officers: every one; raiders: shared)
- POST   /api/days/{day}/assignments                       start a sheet, empty or a copy of another
- PUT    /api/days/{day}/assignments/{sheet_id}            save a sheet (title, shared, notes, groups) at its revision
- DELETE /api/days/{day}/assignments/{sheet_id}            delete a sheet
- POST   /api/days/{day}/assignments/{sheet_id}/roster     load the sheet's roster from a Raid-Helper export
- GET    /api/days/{day}/assignments/{sheet_id}/image.png  the sheet as a picture (the Toad Bot's /postassigns)

The Toad Bot calls the list, roster and picture routes for the officer who used its command, with the hub service token
(rbac/deps.py TOAD_BOT_ASSIGNMENT_CALLS), so it can do nothing that officer cannot.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

import anyio
import structlog
from fastapi import APIRouter, Body, Depends, FastAPI, HTTPException, Path, Request, Response, status
from pydantic import BaseModel, Field

from toads_api.assignments import image
from toads_api.assignments.catalog import GROUPS
from toads_api.assignments.service import (
    GROUP_NOTES_LIMIT,
    NOTES_LIMIT,
    ROWS_LIMIT,
    TITLE_LIMIT,
    TO_LIMIT,
    WHO_LIMIT,
    AssignmentError,
    AssignmentService,
    GroupIn,
    SheetView,
)
from toads_api.comps import raid_helper
from toads_api.rbac import Permission, Principal, can
from toads_api.rbac.deps import get_services, require
from toads_api.services import Services

log = structlog.get_logger(__name__)
router = APIRouter(tags=["assignments"])


def get_assignments(request: Request) -> AssignmentService:
    return get_services(request).assignments


Sheets = Annotated[AssignmentService, Depends(get_assignments)]
Hub = Annotated[Services, Depends(get_services)]
Viewer = Annotated[Principal, Depends(require(Permission.VIEW_ASSIGNMENTS, scoped=True))]
Officer = Annotated[Principal, Depends(require(Permission.MANAGE_ASSIGNMENTS, scoped=True))]
SheetId = Annotated[int, Path(gt=0, lt=2**31)]


class RowIO(BaseModel):
    who: str = Field(default="", max_length=WHO_LIMIT * 2)
    to: str = Field(default="", max_length=TO_LIMIT * 2)
    marker: str = Field(default="", max_length=16)


class GroupIO(BaseModel):
    rows: list[RowIO] = Field(default_factory=list, max_length=ROWS_LIMIT * 2)
    notes: str = Field(default="", max_length=GROUP_NOTES_LIMIT * 2)


class RosterEntryOut(BaseModel):
    name: str
    wow_class: str
    spec: str
    role: str
    confirmed: bool


class SheetOut(BaseModel):
    id: int
    raid_day: str
    title: str
    shared: bool
    notes: str
    # Only the groups with something in them, keyed by group id (catalog.GROUPS).
    groups: dict[str, GroupIO]
    roster: list[RosterEntryOut]
    roster_source: str
    roster_imported_at: datetime | None
    revision: int
    updated_by: str | None
    updated_at: datetime


class NightSheetsOut(BaseModel):
    raid_day: str
    # True for the night's officers: they see every sheet and may change them.
    can_edit: bool
    sheets: list[SheetOut]


class NewSheetIn(BaseModel):
    title: str = Field(min_length=1, max_length=TITLE_LIMIT * 2)
    # Start from a copy of another of the night's sheets.
    copy_of: int | None = Field(default=None, gt=0, lt=2**31)


class SheetIn(BaseModel):
    revision: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=TITLE_LIMIT * 2)
    shared: bool = False
    notes: str = Field(default="", max_length=NOTES_LIMIT * 2)
    groups: dict[str, GroupIO] = Field(default_factory=dict, max_length=len(GROUPS) + 4)


class SkippedOut(BaseModel):
    name: str
    reason: str


class RosterImportOut(BaseModel):
    sheet: SheetOut
    skipped: list[SkippedOut]


def _sheet(v: SheetView) -> SheetOut:
    s = v.sheet
    return SheetOut(
        id=s.id,
        raid_day=s.raid_day,
        title=s.title,
        shared=s.shared,
        notes=s.body.notes,
        groups={
            gid: GroupIO(rows=[RowIO(who=r.who, to=r.to, marker=r.marker) for r in g.rows], notes=g.notes)
            for gid, g in s.body.groups.items()
        },
        roster=[
            RosterEntryOut(name=e.name, wow_class=e.wow_class, spec=e.spec, role=e.role, confirmed=e.confirmed)
            for e in s.roster.entries
        ],
        roster_source=s.roster.source,
        roster_imported_at=s.roster.imported_at,
        revision=s.revision,
        updated_by=v.updated_by_name,
        updated_at=s.updated_at,
    )


def _refused(exc: AssignmentError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=exc.message)


@router.get("/api/days/{day}/assignments")
async def night_sheets(day: str, principal: Viewer, sheets: Sheets, response: Response) -> NightSheetsOut:
    # Unshared sheets are officers' working copies: no cache may keep them.
    response.headers["Cache-Control"] = "no-store"
    officer = can(principal, Permission.MANAGE_ASSIGNMENTS, day)
    views = await anyio.to_thread.run_sync(lambda: sheets.sheets(day, officer=officer))
    return NightSheetsOut(raid_day=day, can_edit=officer, sheets=[_sheet(v) for v in views])


@router.post("/api/days/{day}/assignments", status_code=status.HTTP_201_CREATED)
async def new_sheet(day: str, body: NewSheetIn, principal: Officer, sheets: Sheets) -> SheetOut:
    try:
        view = await anyio.to_thread.run_sync(
            lambda: sheets.create(day, body.title, principal.member_id, copy_of=body.copy_of)
        )
    except AssignmentError as exc:
        raise _refused(exc) from None
    log.info("assignments.added", by=principal.member_id, day=day, sheet=view.sheet.id)
    return _sheet(view)


@router.put("/api/days/{day}/assignments/{sheet_id}")
async def save_sheet(day: str, sheet_id: SheetId, body: SheetIn, principal: Officer, sheets: Sheets) -> SheetOut:
    groups = {gid: GroupIn([(r.who, r.to, r.marker) for r in g.rows], g.notes) for gid, g in body.groups.items()}
    try:
        view = await anyio.to_thread.run_sync(
            lambda: sheets.save(
                day,
                sheet_id,
                revision=body.revision,
                title=body.title,
                shared=body.shared,
                notes=body.notes,
                groups=groups,
                by=principal.member_id,
            )
        )
    except AssignmentError as exc:
        raise _refused(exc) from None
    return _sheet(view)


@router.delete("/api/days/{day}/assignments/{sheet_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_sheet(day: str, sheet_id: SheetId, principal: Officer, sheets: Sheets) -> Response:
    try:
        await anyio.to_thread.run_sync(sheets.remove, day, sheet_id, principal.member_id)
    except AssignmentError as exc:
        raise _refused(exc) from None
    log.info("assignments.removed", by=principal.member_id, day=day, sheet=sheet_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/api/days/{day}/assignments/{sheet_id}/roster")
async def import_roster(
    day: str, sheet_id: SheetId, export: Annotated[dict[str, Any], Body()], principal: Officer, sheets: Sheets
) -> RosterImportOut:
    """Load the sheet's roster from a Raid-Helper export (docs/assignments.md "The roster"): every sign-up still coming,
    confirmed or not yet, by the name they signed up as, with the class and spec it reads as. Unlike the comps import,
    nobody needs to be in the Discord server or on the hub: a roster is names to assign, not members."""
    try:
        signups, skipped = raid_helper.read_export(export, unconfirmed=True)
    except raid_helper.ExportError as exc:
        raise HTTPException(422, detail=str(exc)) from None
    try:
        view = await anyio.to_thread.run_sync(
            lambda: sheets.import_roster(day, sheet_id, signups, raid_helper.SOURCE, principal.member_id)
        )
    except AssignmentError as exc:
        raise _refused(exc) from None
    log.info("assignments.roster", by=principal.member_id, day=day, sheet=sheet_id, signups=len(signups))
    return RosterImportOut(sheet=_sheet(view), skipped=[SkippedOut(name=s.name, reason=s.reason) for s in skipped])


@router.get("/api/days/{day}/assignments/{sheet_id}/image.png")
async def sheet_image(day: str, sheet_id: SheetId, principal: Officer, sheets: Sheets, services: Hub) -> Response:
    try:
        view = await anyio.to_thread.run_sync(sheets.sheet, day, sheet_id)
    except AssignmentError as exc:
        raise _refused(exc) from None
    night = services.raid_days.day(day)
    png = await anyio.to_thread.run_sync(image.render, view.sheet, night.name if night else day)
    return Response(content=png, media_type="image/png", headers={"Cache-Control": "no-store"})


def include_assignments(app: FastAPI) -> None:
    app.include_router(router)
