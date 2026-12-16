"""Signing off a raid night's absences on its Raid-Helper event (docs/absences.md "Raid-Helper").

Raid-Helper has no import for sign-ups, so the hub writes them through Raid-Helper's API instead: each member with an
absence covering the event's date gets an Absence sign-up, and anyone already signed up as something else is moved to
Absence. An officer checks the plan first and then sends it; sending twice changes nothing the second time.

No RBAC or web framework here: the routes decide which raid day the caller may send for.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, tzinfo
from enum import StrEnum

import anyio

from toads_api.absences.service import AbsenceError, AbsenceService, AbsenceView
from toads_api.raid_helper_api import ABSENCE, EventSignup, RaidHelperAPI, RaidHelperError, RaidHelperEvent

# What Raid-Helper's log shows beside the sign-up. Never the member's own note: that is for the night's officers.
REASON = "Absence reported on the toads hub"
# A Raid-Helper event id is the Discord message id of its post.
_EVENT_ID_DIGITS = range(17, 21)
_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


class Action(StrEnum):
    # Not signed up: add an Absence sign-up.
    ADD = "add"
    # Signed up as something else: move that sign-up to Absence.
    SWITCH = "switch"
    # Already Absence: nothing to do.
    ALREADY = "already"


class Outcome(StrEnum):
    PLANNED = "planned"
    SENT = "sent"
    UNCHANGED = "unchanged"
    FAILED = "failed"


@dataclass(frozen=True)
class SignOff:
    member_id: int
    member_name: str
    action: Action
    # The class Raid-Helper has them under now; "" when they are not signed up.
    current_class: str
    outcome: Outcome
    # Why it failed, in Raid-Helper's words; "" otherwise.
    reason: str = ""


@dataclass(frozen=True)
class SignOffPlan:
    event_id: str
    title: str
    night: date
    sign_offs: list[SignOff]


def event_id_from(text: str) -> str:
    """The event id from what an officer pastes: the id, the raid-helper.dev event link or the Discord message link
    (whose last number is the event's message id)."""
    digits = "".join(c if c.isdigit() else " " for c in text).split()
    if not digits or len(digits[-1]) not in _EVENT_ID_DIGITS:
        raise AbsenceError("Paste the Raid-Helper event's link or id", status=422)
    return digits[-1]


class RaidHelperSync:
    def __init__(
        self,
        absences: AbsenceService,
        api: RaidHelperAPI | None,
        discord_ids: Callable[[Iterable[int]], dict[int, int]],
        weekdays: Mapping[str, int],
        day_names: Mapping[str, str],
        guild_id: int,
        zone: tzinfo,
        now: Callable[[], datetime],
    ) -> None:
        self._absences = absences
        self._api = api
        self._discord_ids = discord_ids
        self._weekdays = dict(weekdays)
        self._day_names = dict(day_names)
        self._guild_id = guild_id
        self._zone = zone
        self._now = now

    @property
    def configured(self) -> bool:
        return self._api is not None

    def _require_api(self) -> RaidHelperAPI:
        if self._api is None:
            raise AbsenceError("Raid-Helper is not connected yet; see docs/absences.md", status=503)
        return self._api

    async def _event(self, api: RaidHelperAPI, event_id: str) -> RaidHelperEvent:
        try:
            return await api.event(event_id)
        except RaidHelperError as exc:
            if exc.status == 404:
                raise AbsenceError("Raid-Helper has no event with that id", status=404) from None
            raise AbsenceError(exc.message, status=502) from None

    def _night(self, raid_day: str, event: RaidHelperEvent) -> date:
        """The event's date in guild time, once it is on this server, not yet started and on one of `raid_day`'s
        nights. An event that does not say which server it is on is refused too."""
        if event.server_id != self._guild_id:
            raise AbsenceError("That event is on another Discord server", status=422)
        if event.start <= self._now():
            raise AbsenceError("That event has already started", status=422)
        night = event.start.astimezone(self._zone).date()
        weekday = self._weekdays.get(raid_day)
        if weekday is not None and night.weekday() != weekday:
            name = self._day_names.get(raid_day, raid_day)
            raise AbsenceError(
                f"That event is on {_WEEKDAYS[night.weekday()]} {night.day} {night:%B}, not a {name} raid night",
                status=422,
            )
        return night

    def _sign_offs(self, raid_day: str, night: date, event: RaidHelperEvent) -> list[SignOff]:
        away: dict[int, AbsenceView] = {}
        for a in self._absences.on_night(raid_day, night):
            away.setdefault(a.member_id, a)
        users = self._discord_ids(away)
        out = []
        for member_id, a in away.items():
            user = users.get(member_id)
            if user is None:
                continue
            mine = [s for s in event.signups if s.user_id == user]
            others = _not_absence(mine)
            if not mine:
                action, current = Action.ADD, ""
            elif not others:
                action, current = Action.ALREADY, mine[0].class_name
            else:
                action, current = Action.SWITCH, ", ".join(dict.fromkeys(s.class_name for s in others))
            outcome = Outcome.UNCHANGED if action is Action.ALREADY else Outcome.PLANNED
            out.append(SignOff(member_id, a.member_name, action, current, outcome))
        return sorted(out, key=lambda s: (s.member_name.casefold(), s.member_id))

    async def plan(self, raid_day: str, event_text: str) -> SignOffPlan:
        """Who sending would sign off on the event, and how; changes nothing."""
        api = self._require_api()
        event_id = event_id_from(event_text)
        event = await self._event(api, event_id)
        night = self._night(raid_day, event)
        planned = await anyio.to_thread.run_sync(self._sign_offs, raid_day, night, event)
        return SignOffPlan(event.id or event_id, event.title, night, planned)

    async def send(self, raid_day: str, event_text: str) -> SignOffPlan:
        """Sign off everyone in the plan. One refusal does not stop the rest; each sign-off says how it went."""
        api = self._require_api()
        event_id = event_id_from(event_text)
        event = await self._event(api, event_id)
        night = self._night(raid_day, event)
        planned = await anyio.to_thread.run_sync(self._sign_offs, raid_day, night, event)
        ids = await anyio.to_thread.run_sync(self._discord_ids, [s.member_id for s in planned])
        done = []
        for s in planned:
            if s.action is Action.ALREADY:
                done.append(s)
                continue
            try:
                if s.action is Action.ADD:
                    await api.add_signup(event_id, ids[s.member_id], ABSENCE, REASON)
                else:
                    # Every sign-up they hold that is not Absence yet, so none is left behind in its old class.
                    for signup in _not_absence([x for x in event.signups if x.user_id == ids[s.member_id]]):
                        await api.change_signup(event_id, signup.id, ABSENCE)
            except RaidHelperError as exc:
                done.append(_with(s, Outcome.FAILED, exc.message))
            else:
                done.append(_with(s, Outcome.SENT))
        return SignOffPlan(event.id or event_id, event.title, night, done)


def _not_absence(signups: list[EventSignup]) -> list[EventSignup]:
    return [s for s in signups if s.class_name.casefold() != ABSENCE.casefold()]


def _with(s: SignOff, outcome: Outcome, reason: str = "") -> SignOff:
    return SignOff(s.member_id, s.member_name, s.action, s.current_class, outcome, reason)
