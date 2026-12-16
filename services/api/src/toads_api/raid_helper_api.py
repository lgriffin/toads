"""The few Raid-Helper endpoints the hub calls (https://raid-helper.dev/documentation/api, API v4): read one event with
its sign-ups, add a sign-up to it and move a sign-up to another class. Officers use them to sign off the members who
reported an absence for that night (docs/absences.md "Raid-Helper").

`RaidHelperAPI` is a protocol so tests swap in `toads_api.testing.fake_raid_helper`; nothing here reads the
environment. Every write carries the server's API key (`/apikey` in Discord), which only works on that server's events.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

import httpx
from pydantic import SecretStr

DEFAULT_BASE = "https://raid-helper.xyz/api/v4"
# Raid-Helper's own class for "I can't come". Its other defaults are Bench, Late and Tentative.
ABSENCE = "Absence"
# Raid-Helper's error text can be long; officers only need the gist.
_MESSAGE_LIMIT = 200


class RaidHelperError(Exception):
    """Raid-Helper refused or failed a request. `status` is Raid-Helper's HTTP code (0: it could not be reached).
    Messages never include the API key."""

    def __init__(self, message: str, status: int = 0) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


@dataclass(frozen=True)
class EventSignup:
    """One sign-up on an event. `user_id` is None for a sign-up Raid-Helper made up (a "fake user")."""

    id: str
    user_id: int | None
    name: str
    class_name: str


@dataclass(frozen=True)
class RaidHelperEvent:
    id: str
    title: str
    server_id: int | None
    start: datetime
    signups: list[EventSignup]


class RaidHelperAPI(Protocol):
    async def event(self, event_id: str) -> RaidHelperEvent: ...
    async def add_signup(self, event_id: str, user_id: int, class_name: str, reason: str) -> None: ...
    async def change_signup(self, event_id: str, signup_id: str, class_name: str) -> None: ...


def _int(value: object) -> int | None:
    text = str(value or "").strip()
    return int(text) if text.isdigit() else None


def parse_event(data: dict[str, Any]) -> RaidHelperEvent:
    """An event as Raid-Helper's API sends it. Raid-Helper's own pages read both spellings of a few keys, so this does
    too (`signUps`/`signups`, `startTime`/`starttime`/`unixtime`, `serverId`/`serverid`)."""
    start = _int(data.get("startTime", data.get("starttime", data.get("unixtime"))))
    try:
        when = datetime.fromtimestamp(start, UTC) if start is not None else None
    except (OverflowError, OSError, ValueError):
        when = None
    if when is None:
        raise RaidHelperError("Raid-Helper sent an event without a start time", status=502)
    signups = []
    for s in data.get("signUps", data.get("signups")) or []:
        if not isinstance(s, dict):
            continue
        signups.append(
            EventSignup(
                id=str(s.get("id", "")),
                user_id=_int(s.get("userId", s.get("userid"))),
                name=str(s.get("name") or ""),
                class_name=str(s.get("className") or s.get("class") or ""),
            )
        )
    return RaidHelperEvent(
        id=str(data.get("id", data.get("raidId", ""))),
        title=str(data.get("title") or data.get("displayTitle") or ""),
        server_id=_int(data.get("serverId", data.get("serverid"))),
        start=when,
        signups=signups,
    )


def _refusal(response: httpx.Response) -> RaidHelperError:
    """Raid-Helper's reason, when it gives one in JSON, else the status alone."""
    reason = ""
    try:
        body = response.json()
    except ValueError:
        body = None
    if isinstance(body, dict):
        reason = str(body.get("reason") or body.get("message") or body.get("error") or "").strip()
    if response.status_code == 401 or response.status_code == 403:
        reason = reason or "the API key was refused; refresh it with /apikey"
    text = f"Raid-Helper answered {response.status_code}" + (f": {reason}" if reason else "")
    return RaidHelperError(text[:_MESSAGE_LIMIT], status=response.status_code)


class HttpRaidHelper:
    def __init__(self, http: httpx.AsyncClient, api_key: SecretStr, api_base: str = DEFAULT_BASE) -> None:
        self._http = http
        self._key = api_key
        self._base = api_base.rstrip("/")

    def _headers(self) -> dict[str, str]:
        return {"Authorization": self._key.get_secret_value(), "Content-Type": "application/json; charset=utf-8"}

    async def _send(self, method: str, path: str, body: dict[str, Any] | None = None) -> httpx.Response:
        try:
            response = await self._http.request(method, f"{self._base}{path}", headers=self._headers(), json=body)
        except httpx.HTTPError:
            raise RaidHelperError("Raid-Helper could not be reached; try again in a minute") from None
        if response.status_code >= 400:
            raise _refusal(response)
        return response

    async def event(self, event_id: str) -> RaidHelperEvent:
        try:
            data = (await self._send("GET", f"/events/{event_id}")).json()
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise RaidHelperError("Raid-Helper sent something that is not an event", status=502)
        return parse_event(data)

    async def add_signup(self, event_id: str, user_id: int, class_name: str, reason: str) -> None:
        body = {"userId": str(user_id), "className": class_name, "notify": False, "reason": reason}
        await self._send("POST", f"/events/{event_id}/signups", body)

    async def change_signup(self, event_id: str, signup_id: str, class_name: str) -> None:
        await self._send("PATCH", f"/events/{event_id}/signups/{signup_id}", {"className": class_name})
