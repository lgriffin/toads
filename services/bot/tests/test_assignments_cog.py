"""`/postassigns` and `/raidhelper roster`: the Toad Bot carries assignment sheets between the hub and Discord as the
officer who used the command (docs/assignments.md)."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import discord
import httpx
from pydantic import SecretStr
from toads_bot.cogs.assignments import Assignments, caption, sheet_choices
from toads_bot.cogs.raid_helper import MAX_EXPORT_BYTES, RaidHelper, roster_summary
from toads_bot.hub import HubClient

NIGHTS = [{"id": "wed", "name": "Wednesday"}, {"id": "sun", "name": "Sunday"}]
SHEETS = {"sheets": [{"id": 12, "title": "Molten Core"}, {"id": 9, "title": "Onyxia"}]}
PNG = b"\x89PNG\r\n\x1a\nfake"


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def interaction(user_id: int = 7, night: str | None = None) -> Any:
    return SimpleNamespace(
        user=SimpleNamespace(id=user_id),
        namespace=SimpleNamespace(night=night),
        channel_id=55,
        response=SimpleNamespace(send_message=AsyncMock(), defer=AsyncMock()),
        followup=SimpleNamespace(send=AsyncMock()),
    )


def hub(seen: list[httpx.Request], *, sheets: int = 200, picture: int = 200, roster: int = 200) -> HubClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/public/raid-nights":
            return httpx.Response(200, json=NIGHTS)
        seen.append(request)
        if request.url.path.endswith("/image.png"):
            return httpx.Response(picture, content=PNG if picture == 200 else b"{}")
        if request.url.path.endswith("/roster"):
            body = {"sheet": {"id": 12, "title": "Molten Core", "roster": [{"name": "Rezz"}]}, "skipped": []}
            return httpx.Response(
                roster, json=body if roster == 200 else {"detail": "That is not a Raid-Helper export"}
            )
        return httpx.Response(sheets, json=SHEETS if sheets == 200 else {"detail": "Forbidden"})

    return HubClient("http://hub", SecretStr("svc"), transport=httpx.MockTransport(handler))


def test_the_sheet_is_posted_to_the_channel_as_the_officers_picture() -> None:
    seen: list[httpx.Request] = []
    i = interaction(user_id=1234)
    run(Assignments(hub(seen)).run_post(i, "Wednesday", 12))
    assert [r.url.path for r in seen] == ["/api/days/wed/assignments", "/api/days/wed/assignments/12/image.png"]
    assert all(r.headers["x-toads-acting-member"] == "1234" for r in seen)
    assert i.response.defer.call_args.kwargs["ephemeral"] is True
    note, post = i.followup.send.call_args_list
    assert note.args == ("Posting Wednesday's sheet 12.",) and note.kwargs == {"ephemeral": True}
    assert post.kwargs["content"] == "**Molten Core**: Wednesday's assignments"
    assert "ephemeral" not in post.kwargs
    assert isinstance(post.kwargs["file"], discord.File)
    assert post.kwargs["file"].filename == "assignments-12.png"
    mentions = post.kwargs["allowed_mentions"]
    assert (mentions.everyone, mentions.roles, mentions.users) == (False, False, False)


def test_refusals_are_told_to_the_officer_alone_and_nothing_is_posted() -> None:
    for kwargs, night, sheet, words in [
        ({"sheets": 403}, "wed", 12, "Only that night's officers"),
        ({"picture": 403}, "wed", 12, "Only that night's officers"),
        ({"picture": 500}, "wed", 12, "The hub refused"),
        ({}, "wed", 99, "Wednesday has no assignment sheet 99"),
        ({}, "Friday", 12, "no raid night called Friday"),
    ]:
        i = interaction()
        run(Assignments(hub([], **kwargs)).run_post(i, night, sheet))
        (refused,) = i.followup.send.call_args_list
        assert words in refused.args[0], words
        assert refused.kwargs == {"ephemeral": True}


def test_a_hub_that_does_not_answer_is_explained() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/public/raid-nights":
            return httpx.Response(200, json=NIGHTS)
        raise httpx.ConnectError("down")

    for handler in (down, lambda request: httpx.Response(503)):
        i = interaction()
        client = HubClient("http://hub", SecretStr("svc"), transport=httpx.MockTransport(handler))
        run(Assignments(client).run_post(i, "wed", 12))
        assert "not answering" in i.followup.send.call_args.args[0]


def test_a_picture_discord_will_not_take_is_explained() -> None:
    i = interaction()
    response = SimpleNamespace(status=413, reason="Payload Too Large")
    i.followup.send.side_effect = [None, discord.HTTPException(response, "too large"), None]  # type: ignore[arg-type]
    run(Assignments(hub([])).run_post(i, "wed", 12))
    assert "would not take the picture" in i.followup.send.call_args.args[0]


def test_the_sheet_choices_follow_the_night_picked() -> None:
    assert [c.value for c in sheet_choices(SHEETS, "")] == [12, 9]
    assert [c.name for c in sheet_choices(SHEETS, "ony")] == ["9 · Onyxia"]
    assert [c.value for c in sheet_choices(SHEETS, "12")] == [12]
    assert sheet_choices({}, "") == []
    cog = Assignments(hub([]))
    assert [c.value for c in run(cog.sheet_choices(interaction(night="wed"), ""))] == [12, 9]
    assert run(cog.sheet_choices(interaction(night=None), "")) == []
    assert run(cog.sheet_choices(interaction(night="Friday"), "")) == []
    assert run(Assignments(hub([], sheets=403)).sheet_choices(interaction(night="wed"), "")) == []
    assert [c.value for c in run(cog.night_choices(interaction(), "sun"))] == ["sun"]
    assert caption("Sunday", {"title": "Onyxia"}) == "**Onyxia**: Sunday's assignments"


def attachment(raw: bytes, size: int | None = None) -> Any:
    return SimpleNamespace(size=len(raw) if size is None else size, read=AsyncMock(return_value=raw))


def test_a_roster_export_goes_onto_the_sheet_as_the_officer() -> None:
    seen: list[httpx.Request] = []
    i = interaction(user_id=1234)
    export = {"slots": [{"name": "Rezz", "userId": "1", "className": "Tank", "specName": "Protection"}]}
    run(RaidHelper(hub(seen)).run_roster(i, "Sunday", 12, attachment(json.dumps(export).encode())))
    (request,) = seen
    assert request.url.path == "/api/days/sun/assignments/12/roster"
    assert request.headers["x-toads-acting-member"] == "1234"
    assert json.loads(request.content) == export
    assert i.followup.send.call_args.args[0].startswith("Loaded 1 sign-ups onto Sunday's sheet 12 (Molten Core).")


def test_roster_refusals_are_explained() -> None:
    for kwargs, words in [({"roster": 404}, "Sunday has no assignment sheet 12"), ({"roster": 422}, "could not read")]:
        i = interaction()
        run(RaidHelper(hub([], **kwargs)).run_roster(i, "sun", 12, attachment(b"{}")))
        assert words in i.followup.send.call_args.args[0]
    too_big = interaction()
    run(RaidHelper(hub([])).run_roster(too_big, "sun", 12, attachment(b"{}", size=MAX_EXPORT_BYTES + 1)))
    assert "too big" in too_big.response.send_message.call_args.args[0]

    def down(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/public/raid-nights":
            return httpx.Response(200, json=NIGHTS)
        raise httpx.ConnectError("down")

    i = interaction()
    client = HubClient("http://hub", SecretStr("svc"), transport=httpx.MockTransport(down))
    run(RaidHelper(client).run_roster(i, "sun", 12, attachment(b"{}")))
    assert "not answering" in i.followup.send.call_args.args[0]


def test_an_export_discord_will_not_hand_over_is_explained() -> None:
    seen: list[httpx.Request] = []
    i = interaction()
    response = SimpleNamespace(status=404, reason="Not Found")
    broken = SimpleNamespace(size=2, read=AsyncMock(side_effect=discord.NotFound(response, "gone")))  # type: ignore[arg-type]
    run(RaidHelper(hub(seen)).run_roster(i, "sun", 12, broken))
    assert seen == []
    assert "Attach it again" in i.followup.send.call_args.args[0]


def test_roster_summary_lists_who_was_left_out() -> None:
    rows = [{"name": f"Seat{i}", "reason": "Not confirmed"} for i in range(17)]
    text = roster_summary("Sunday", {"sheet": {"id": 3, "title": "Onyxia", "roster": [{}] * 20}, "skipped": rows})
    assert text.startswith("Loaded 20 sign-ups onto Sunday's sheet 3 (Onyxia).")
    assert "- Seat0: Not confirmed" in text
    assert "- and 2 more" in text
    assert "not confirmed yet" not in text
    assert text.endswith("post the sheet with /postassigns.")
    roster = [{"confirmed": True}, {"confirmed": False}, {"confirmed": False}]
    pending = roster_summary("Sunday", {"sheet": {"id": 3, "title": "Onyxia", "roster": roster}, "skipped": []})
    assert "2 of them are not confirmed yet" in pending
