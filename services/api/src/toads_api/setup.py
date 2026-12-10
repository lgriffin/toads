"""The first sign-in setup (REQ-HUB-ME-007, docs/setup.md): a trial or raider names their main, specs and alts.

Sign-in sends a trial or raider to /setup until they finish it (`needs_setup`); anyone may rerun it from the account
menu. The page claims characters from the guild's logs through the claim routes and sets specs through
/api/me/specs; this module holds what those do not:

- GET    /api/me/setup                    whether setup is done, and the characters named that the logs have not seen
- POST   /api/me/setup/characters         name a character by name and class: claimed at once if the logs know it,
                                          else kept until they do
- DELETE /api/me/setup/characters/{id}    drop a named character
- POST   /api/me/setup/main               make a character just claimed the first main
- POST   /api/me/setup/done               finish setup
- POST   /api/me/setup/characters/{id}/match   "Match to raid logs": look for one named character in the guild's
                                          logs now, and claim it if they have it
- POST   /api/worker/declared-characters/match   the worker, with the service token, after each sync: claim every
                                          member's named characters the logs now know (REQ-HUB-ME-009)

A member's first main is theirs to name, while they hold no approved character but that one. After that, changing the
main is a main swap that officers approve (toads_api.main_swaps). Every route acts on the caller's own member id,
taken from the session, never from the request.
"""

from __future__ import annotations

import unicodedata
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

import anyio
from fastapi import APIRouter, Depends, HTTPException, Response, status
from hub_db import CharacterClaim, ClaimStatus, DeclaredCharacter, Member, main_claim
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from toads_api import audit
from toads_api.claims import ClaimOut, claim_character
from toads_api.community.deps import require_service
from toads_api.comps.catalog import CLASSES
from toads_api.rbac.deps import get_services, require
from toads_api.rbac.permissions import HubRole, Permission, Principal, can
from toads_api.services import Services

router = APIRouter()
worker = APIRouter(prefix="/api/worker", tags=["worker"], dependencies=[Depends(require_service)])

Claimant = Annotated[Principal, Depends(require(Permission.CLAIM_CHARACTER))]
Hub = Annotated[Services, Depends(get_services)]


class DeclareIn(BaseModel):
    name: str = Field(min_length=2, max_length=64)
    wow_class: str = Field(max_length=16)
    main: bool = False


class MainIn(BaseModel):
    character_id: int = Field(gt=0)


class DeclaredOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    wow_class: str
    main: bool


class MainOut(BaseModel):
    name: str
    # approved: their main now; pending: claimed and named main, waiting for an officer; not_in_logs: named here and
    # waiting for its first logged raid with the guild.
    status: Literal["approved", "pending", "not_in_logs"]


class SetupOut(BaseModel):
    done: bool
    main: MainOut | None
    # Characters the member named that the guild's logs have not seen yet, oldest first.
    declared: list[DeclaredOut]
    # Whether the member may still name their first main here (they hold no approved character but the one named).
    main_open: bool


class DeclaredResult(BaseModel):
    """A named character: a claim when the logs know it, else the kept row."""

    claim: ClaimOut | None = None
    declared: DeclaredOut | None = None


def _fold(name: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", name).split()).casefold()


def _bare(name: str) -> str:
    """The name folded as `_fold` does, without a "-Realm" ending; accents kept."""
    return _fold(unicodedata.normalize("NFKC", name).split("-", 1)[0])


def _tidy(name: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", name).split())


def needs_setup(services: Services, principal: Principal) -> bool:
    """True while a trial, raider or officer has not finished the setup. Every member may open it and add characters,
    but only those a raid night's role holds are sent there at sign-in."""
    if not can(principal, Permission.CLAIM_CHARACTER) or principal.role_for(None) is HubRole.MEMBER:
        return False
    with services.db() as db:
        member = db.get(Member, principal.member_id)
        return member is not None and member.setup_done_at is None


def _claims(db: Session, member_id: int) -> list[CharacterClaim]:
    """The member's live claims (approved or pending), oldest first."""
    return list(
        db.scalars(
            select(CharacterClaim)
            .where(CharacterClaim.member_id == member_id, CharacterClaim.status != ClaimStatus.REJECTED)
            .order_by(CharacterClaim.id)
        )
    )


def _declared(db: Session, member_id: int) -> list[DeclaredCharacter]:
    return list(
        db.scalars(
            select(DeclaredCharacter).where(DeclaredCharacter.member_id == member_id).order_by(DeclaredCharacter.id)
        )
    )


def _main(db: Session, member: Member | None) -> MainOut | None:
    """The member's main as setup shows it. The main they named comes first, approved or not: the claim they named
    (members.main_character_id), else a named main the logs have not seen. Only with neither does Me's own rule show:
    their first approved claim. An alt approved by nickname never stands in for a main they named."""
    if member is None:
        return None
    claims = _claims(db, member.id)
    named = next((c for c in claims if c.character_id == member.main_character_id), None)
    if named is not None:
        return MainOut(
            name=named.character_name, status="approved" if named.status is ClaimStatus.APPROVED else "pending"
        )
    if (kept := next((d for d in _declared(db, member.id) if d.main), None)) is not None:
        return MainOut(name=kept.name, status="not_in_logs")
    if (first := main_claim(None, [c for c in claims if c.status is ClaimStatus.APPROVED])) is not None:
        return MainOut(name=first.character_name, status="approved")
    return None


def _main_open(db: Session, member: Member | None) -> bool:
    """The first main is the member's to name until they have an approved one: from then on, the main changes only by
    a main swap that officers approve."""
    if member is None:
        return False
    main = _main(db, member)
    return main is None or main.status != "approved"


def _name_main(db: Session, member: Member, character_id: int | None) -> None:
    """Make a claimed character (or, with None, the named row the caller marks) the member's one named main."""
    member.main_character_id = character_id
    for d in _declared(db, member.id):
        d.main = False
    if character_id is not None:
        audit.record(db, actor=member.id, action="setup.main", target=f"character {character_id}", raid_day=None)


def _locked_member(db: Session, member_id: int) -> Member | None:
    # Locked, so two setup calls at once from one member read and write its main and named rows one after the other.
    return db.scalar(select(Member).where(Member.id == member_id).with_for_update())


def _known(services: Services, name: str) -> int | None:
    """The id of the one character in the guild's logs this name means, if any (REQ-HUB-ME-009): the same name ignoring
    case, accents and spacing, with any "-Realm" dropped (`match_key`). When accents alone tell two logged characters
    apart (Hopscotch and Höpscotch), only the exact spelling matches; a name that could be either matches neither and
    stays named, for the member to pick from the search."""
    pick = _candidates(services, name)
    return pick[0] if len(pick) == 1 else None


def _candidates(services: Services, name: str) -> list[int]:
    """The ids of the logged characters this name could mean: the exact spelling if the logs have it, else every
    character whose name matches it ignoring accents (see `_known`)."""
    found = services.characters.find(name)
    exact = [c for c in found if _fold(c.name) == _bare(name)]
    return [c.id for c in exact or found]


def _settle(services: Services, principal: Principal, row_id: int, character_id: int) -> ClaimOut | None:
    """A named character the logs now know: claim it (unless the member already holds or was refused it), make it the
    main if it was the named main and the main is still open, and drop the row. Someone else's live claim keeps the
    row, for an officer to sort out. Returns a claim made here."""
    with services.db() as db:
        existing = db.scalar(select(CharacterClaim).where(CharacterClaim.character_id == character_id))
        theirs = existing is not None and existing.member_id == principal.member_id
        if existing is not None and not theirs and existing.status is not ClaimStatus.REJECTED:
            return None
    made: ClaimOut | None = None
    if not theirs:
        try:
            made, _ = claim_character(services, principal, character_id)
        except (HTTPException, IntegrityError):
            return None
    with services.db.begin() as db:
        member = _locked_member(db, principal.member_id)
        row = db.get(DeclaredCharacter, row_id)
        if row is None or member is None:
            return made
        # A claim of theirs an officer turned down stays turned down: the row goes, the claim is not asked again.
        live = theirs and existing is not None and existing.status is not ClaimStatus.REJECTED
        if row.main and (made is not None or live) and _main_open(db, member):
            _name_main(db, member, character_id)
        db.delete(row)
    return made


def _resolve(services: Services, principal: Principal) -> list[ClaimOut]:
    """Turn the named characters the logs now know into claims, as a claim from the picker would be."""
    with services.db() as db:
        rows = [(d.id, d.name) for d in _declared(db, principal.member_id)]
    found = [(row_id, character_id) for row_id, name in rows if (character_id := _known(services, name)) is not None]
    settled = (_settle(services, principal, row_id, character_id) for row_id, character_id in found)
    return [claim for claim in settled if claim is not None]


def _state(services: Services, principal: Principal) -> SetupOut:
    with services.db() as db:
        member = db.get(Member, principal.member_id)
        return SetupOut(
            done=member is not None and member.setup_done_at is not None,
            main=_main(db, member),
            declared=[DeclaredOut.model_validate(d) for d in _declared(db, principal.member_id)],
            main_open=_main_open(db, member),
        )


async def _notify(services: Services, claims: list[ClaimOut]) -> None:
    # The same FYI or ask the claim route sends, so a named character reaches #officers like any other claim.
    for claim in claims:
        await services.notifier.notify_officers(
            {
                "kind": "claim_pending" if claim.status is ClaimStatus.PENDING else "claim_auto_approved",
                "claim_id": claim.id,
                "character": claim.character_name,
                "raid_day": claim.raid_day_id,
            }
        )


@router.get("/api/me/setup")
async def my_setup(principal: Claimant, services: Hub) -> SetupOut:
    # Viewing the hub as another role is read only (docs/admin.md "View as"): show the setup, settle nothing.
    if principal.viewing_as is None:
        await _notify(services, await anyio.to_thread.run_sync(_resolve, services, principal))
    return await anyio.to_thread.run_sync(_state, services, principal)


def _refuse_closed_main(services: Services, principal: Principal) -> None:
    with services.db() as db:
        if not _main_open(db, db.get(Member, principal.member_id)):
            raise HTTPException(status.HTTP_409_CONFLICT, detail="Ask your officers to swap your main")


def _declare(services: Services, principal: Principal, body: DeclareIn) -> DeclaredResult:
    name = _tidy(body.name)
    if body.wow_class not in CLASSES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Unknown class")
    if body.main:
        _refuse_closed_main(services, principal)
    if (character_id := _known(services, name)) is not None:
        claim, _ = claim_character(services, principal, character_id)
        if body.main:
            _set_main(services, principal, character_id)
        return DeclaredResult(claim=claim)
    with services.db.begin() as db:
        member = _locked_member(db, principal.member_id)
        if member is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="No such member")
        # The same name, capitals, spacing and any realm aside; accents count, as they can tell two characters apart.
        if any(_bare(d.name) == _bare(name) for d in _declared(db, member.id)):
            raise HTTPException(status.HTTP_409_CONFLICT, detail="Already named")
        if body.main:
            # The named row becomes the one main: no claim stands in for it any more.
            _name_main(db, member, None)
        row = DeclaredCharacter(member_id=member.id, name=name, wow_class=body.wow_class, main=body.main)
        db.add(row)
        db.flush()
        return DeclaredResult(declared=DeclaredOut.model_validate(row))


@router.post("/api/me/setup/characters", status_code=status.HTTP_201_CREATED)
async def declare_character(body: DeclareIn, principal: Claimant, services: Hub) -> DeclaredResult:
    try:
        result = await anyio.to_thread.run_sync(_declare, services, principal, body)
    except IntegrityError:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Character already claimed") from None
    if result.claim is not None:
        await _notify(services, [result.claim])
    return result


def _drop(services: Services, principal: Principal, row_id: int) -> None:
    with services.db.begin() as db:
        row = db.get(DeclaredCharacter, row_id)
        if row is None or row.member_id != principal.member_id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="No such character")
        db.delete(row)


@router.delete("/api/me/setup/characters/{row_id}", status_code=status.HTTP_204_NO_CONTENT)
async def drop_character(row_id: int, principal: Claimant, services: Hub) -> Response:
    await anyio.to_thread.run_sync(_drop, services, principal, row_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _set_main(services: Services, principal: Principal, character_id: int) -> None:
    with services.db.begin() as db:
        member = _locked_member(db, principal.member_id)
        held = db.scalar(
            select(CharacterClaim).where(
                CharacterClaim.character_id == character_id,
                CharacterClaim.member_id == principal.member_id,
                CharacterClaim.status != ClaimStatus.REJECTED,
            )
        )
        if held is None or member is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Claim the character first")
        if member.main_character_id == character_id:
            return
        if not _main_open(db, member):
            raise HTTPException(status.HTTP_409_CONFLICT, detail="Ask your officers to swap your main")
        _name_main(db, member, character_id)


@router.post("/api/me/setup/main", status_code=status.HTTP_204_NO_CONTENT)
async def set_first_main(body: MainIn, principal: Claimant, services: Hub) -> Response:
    await anyio.to_thread.run_sync(_set_main, services, principal, body.character_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _finish(services: Services, principal: Principal) -> dict[str, Any]:
    with services.db.begin() as db:
        member = db.get(Member, principal.member_id)
        if member is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="No such member")
        member.setup_done_at = datetime.fromtimestamp(services.clock(), UTC)
        return {"done": True}


@router.post("/api/me/setup/done")
async def finish_setup(principal: Claimant, services: Hub) -> dict[str, Any]:
    return await anyio.to_thread.run_sync(_finish, services, principal)


class MatchOut(BaseModel):
    # Claims made from named characters on this run, and the named characters still waiting for the logs.
    claimed: int
    waiting: int


def _as_principal(member: Member) -> Principal:
    """The member as their claims see them when the worker matches for them: their server nickname (a match on it
    approves the claim at once, as at the claim route) and the nights their roles put them on at their last sign-in."""
    days = {day: HubRole.RAIDER for day in member.raid_days or []}
    return Principal(member_id=member.id, display_name=member.display_name, day_roles=days)


def _match_everyone(services: Services) -> tuple[list[ClaimOut], int]:
    with services.db() as db:
        owners = db.scalars(select(DeclaredCharacter.member_id).distinct()).all()
        # Only members a raid night's role holds now (members.raid_days, kept current by the roster sync with their
        # nickname): someone who lost their roles or left the server has no nights, and their names wait for their
        # own visit to /setup, where the claim rules see who they are at that moment.
        members = [_as_principal(m) for m in db.scalars(select(Member).where(Member.id.in_(owners))) if m.raid_days]
    claims = [claim for principal in members for claim in _resolve(services, principal)]
    with services.db() as db:
        waiting = len(db.scalars(select(DeclaredCharacter.id)).all())
    return claims, waiting


@worker.post("/declared-characters/match")
async def match_declared(services: Hub) -> MatchOut:
    """Every member's named characters the guild's logs now know become claims, as a visit to /setup would make them,
    so a character named by hand is claimed on its first logged raid (docs/setup.md)."""
    claims, waiting = await anyio.to_thread.run_sync(_match_everyone, services)
    await _notify(services, claims)
    return MatchOut(claimed=len(claims), waiting=waiting)


class MatchOneOut(BaseModel):
    # claimed: the logs have it and it is the member's claim now (pending or approved, see `claim`), or was already
    # theirs. not_in_logs: no logged raid has it yet. ambiguous: the name could mean two logged characters (accents
    # alone tell them apart); pick the right one from the search. held: someone else holds or waits on it; ask an
    # officer.
    result: Literal["claimed", "not_in_logs", "ambiguous", "held"]
    claim: ClaimOut | None = None


def _match_one(services: Services, principal: Principal, row_id: int) -> tuple[MatchOneOut, bool]:
    """The result, and whether it made a new claim (which #officers hears about)."""
    with services.db() as db:
        row = db.get(DeclaredCharacter, row_id)
        if row is None or row.member_id != principal.member_id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="No such character")
        name = row.name
    found = _candidates(services, name)
    if not found:
        return MatchOneOut(result="not_in_logs"), False
    if len(found) > 1:
        return MatchOneOut(result="ambiguous"), False
    made = _settle(services, principal, row_id, found[0])
    if made is not None:
        return MatchOneOut(result="claimed", claim=made), True
    with services.db() as db:
        if db.get(DeclaredCharacter, row_id) is not None:
            return MatchOneOut(result="held"), False
        # Already theirs (claimed from the search, or settled by the scheduler): report that claim as it stands,
        # pending, approved or turned down.
        mine = db.scalar(
            select(CharacterClaim).where(
                CharacterClaim.character_id == found[0], CharacterClaim.member_id == principal.member_id
            )
        )
        return MatchOneOut(result="claimed", claim=None if mine is None else ClaimOut.model_validate(mine)), False


@router.post("/api/me/setup/characters/{row_id}/match")
async def match_named_character(row_id: int, principal: Claimant, services: Hub) -> MatchOneOut:
    """ "Match to raid logs" (REQ-HUB-ME-010): the member asks now, rather than waiting for the scheduler's next run.
    A match becomes their claim with the usual rules, and the character's raids and stats follow once it is
    approved."""
    result, new = await anyio.to_thread.run_sync(_match_one, services, principal, row_id)
    if new and result.claim is not None:
        await _notify(services, [result.claim])
    return result
