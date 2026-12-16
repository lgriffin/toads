"""An in-memory Raid-Helper for tests: events with their sign-ups, and the same refusals the real API gives (an unknown
event is a 404; `refuse` names users whose sign-up Raid-Helper turns down, as it does when an event disables Absence).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime

from toads_api.raid_helper_api import EventSignup, RaidHelperError, RaidHelperEvent


@dataclass
class FakeRaidHelper:
    events: dict[str, RaidHelperEvent] = field(default_factory=dict)
    refuse: set[int] = field(default_factory=set)
    # Every write, in order, as (method, event id, user id or sign-up id, class name).
    calls: list[tuple[str, str, str, str]] = field(default_factory=list)

    def add_event(self, event_id: str, start: datetime, server_id: int | None, title: str = "Karazhan") -> None:
        self.events[event_id] = RaidHelperEvent(event_id, title, server_id, start, [])

    def sign_up(self, event_id: str, user_id: int, class_name: str, name: str = "") -> None:
        event = self.events[event_id]
        signup = EventSignup(str(len(event.signups) + 1), user_id, name or str(user_id), class_name)
        self.events[event_id] = replace(event, signups=[*event.signups, signup])

    def class_of(self, event_id: str, user_id: int) -> str | None:
        return next((s.class_name for s in self.events[event_id].signups if s.user_id == user_id), None)

    def _get(self, event_id: str) -> RaidHelperEvent:
        if event_id not in self.events:
            raise RaidHelperError("Raid-Helper answered 404", status=404)
        return self.events[event_id]

    async def event(self, event_id: str) -> RaidHelperEvent:
        return self._get(event_id)

    async def add_signup(self, event_id: str, user_id: int, class_name: str, reason: str) -> None:
        self._get(event_id)
        if user_id in self.refuse:
            raise RaidHelperError("Raid-Helper answered 400: Absence is disabled", status=400)
        self.calls.append(("add", event_id, str(user_id), class_name))
        self.sign_up(event_id, user_id, class_name)

    async def change_signup(self, event_id: str, signup_id: str, class_name: str) -> None:
        event = self._get(event_id)
        signup = next(s for s in event.signups if s.id == signup_id)
        if signup.user_id in self.refuse:
            raise RaidHelperError("Raid-Helper answered 400: Absence is disabled", status=400)
        self.calls.append(("change", event_id, signup_id, class_name))
        changed = [replace(s, class_name=class_name) if s.id == signup_id else s for s in event.signups]
        self.events[event_id] = replace(event, signups=changed)
