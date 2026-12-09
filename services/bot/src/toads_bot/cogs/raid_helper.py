"""`/raidhelper import`: an officer hands the Toad Bot a Raid-Helper export (https://raid-helper.dev) and the hub
pre-fills the specs of everyone it seats (docs/comps.md "Importing from Raid-Helper"). `/raidhelper roster` loads the
same file onto one of the night's assignment sheets as its roster (docs/assignments.md "The roster").

The bot only carries the file. The hub decides who may import: it reads the sender's roles from Discord and accepts
the import only from that night's officers, global officers and super admins.
"""

from __future__ import annotations

import json
import logging
from typing import Any

import discord
import httpx
from discord import app_commands
from discord.ext import commands

from toads_bot.hub import HubClient

log = logging.getLogger(__name__)

# Raid-Helper's exports are a few tens of kilobytes; a much bigger file is not one.
MAX_EXPORT_BYTES = 512 * 1024
# What a refusal from the hub means, in words for the officer.
REFUSALS = {
    401: (
        "The hub did not accept the Toad Bot's call. Tell a super admin: the bot and the API may hold different "
        "TOADS_HUB_SERVICE_TOKEN values, or the API is older than the bot."
    ),
    403: "Only that night's officers can import its sign-ups.",
    404: "The hub has no such raid night.",
    503: "Discord is not answering the hub right now. Try again in a minute.",
}
OUTCOMES = (
    ("added", "pre-filled"),
    ("updated", "updated from an earlier import"),
    ("unchanged", "already up to date"),
    ("kept", "kept (they set their own on Me)"),
    ("skipped", "skipped"),
)


class NightsUnavailable(Exception):
    """The hub's list of raid nights could not be read."""


def read_export(raw: bytes) -> dict[str, Any] | None:
    """The export as JSON, or None when the file is not a JSON object."""
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def import_summary(night: str, result: dict[str, Any]) -> str:
    """What the import did, for the officer who ran it: the counts, then who was skipped and why."""
    counts = [f"{result[key]} {words}" for key, words in OUTCOMES if result.get(key)]
    lines = [f"Raid-Helper import for {night}: " + (", ".join(counts) if counts else "nobody to import") + "."]
    skipped = [r for r in result.get("rows", []) if r.get("outcome") == "skipped"]
    for row in skipped[:15]:
        lines.append(f"- {row.get('name')}: {row.get('reason')}")
    if len(skipped) > 15:
        lines.append(f"- and {len(skipped) - 15} more")
    lines.append("Members see what was imported on Me, and can change it there.")
    return "\n".join(lines)[:2000]


def refusal(response: httpx.Response) -> str:
    if response.status_code in REFUSALS:
        return REFUSALS[response.status_code]
    try:
        detail = response.json().get("detail")
    except ValueError:
        detail = None
    if isinstance(detail, str):
        return f"The hub could not read that export: {detail}"
    return f"The hub refused the import ({response.status_code})."


async def resolve_night(hub: HubClient, typed: str) -> tuple[str, str] | None:
    """The night's (id, name) from what was typed or picked: its id ("sun") from the list, or its name ("Sunday") typed
    before the list came up. None when no night matches. Raises NightsUnavailable when the hub's list cannot be read,
    rather than guessing an id from a name."""
    wanted = typed.strip().casefold()
    try:
        nights = await hub.raid_nights()
        pairs = [(str(n["id"]), str(n["name"])) for n in nights]
    except (httpx.HTTPError, ValueError, TypeError, KeyError) as e:
        raise NightsUnavailable from e
    return next(((i, n) for i, n in pairs if wanted in (i.casefold(), n.casefold())), None)


async def night_choices(hub: HubClient, current: str) -> list[app_commands.Choice[str]]:
    """The raid nights matching what has been typed, for a command's `night` option."""
    try:
        nights = await hub.raid_nights()
    except (httpx.HTTPError, ValueError):
        return []
    wanted = current.strip().lower()
    return [
        app_commands.Choice(name=n["name"], value=n["id"])
        for n in nights
        if wanted in n["name"].lower() or wanted in n["id"]
    ][:25]


def roster_summary(night: str, result: dict[str, Any]) -> str:
    """What a roster import did, for the officer who ran it: who is on the sheet now, then who was skipped and why."""
    sheet = result.get("sheet") or {}
    roster = sheet.get("roster") or []
    lines = [f"Loaded {len(roster)} sign-ups onto {night}'s sheet {sheet.get('id')} ({sheet.get('title', '')})."]
    pending = sum(1 for e in roster if isinstance(e, dict) and e.get("confirmed") is False)
    if pending:
        lines.append(f"{pending} of them are not confirmed yet; load the export again once they are.")
    skipped = result.get("skipped") or []
    for row in skipped[:15]:
        lines.append(f"- {row.get('name')}: {row.get('reason')}")
    if len(skipped) > 15:
        lines.append(f"- and {len(skipped) - 15} more")
    lines.append("Assign them on the hub, then post the sheet with /postassigns.")
    return "\n".join(lines)[:2000]


class RaidHelper(commands.Cog):
    group = app_commands.Group(name="raidhelper", description="Raid-Helper sign-ups on the Toads Hub")

    def __init__(self, hub: HubClient) -> None:
        self.hub = hub

    async def night_choices(
        self, interaction: discord.Interaction[Any], current: str
    ) -> list[app_commands.Choice[str]]:
        return await night_choices(self.hub, current)

    @group.command(name="import", description="Pre-fill members' specs from a Raid-Helper export")
    @app_commands.describe(night="The raid night the sign-ups are for", export="The file Raid-Helper exported")
    @app_commands.autocomplete(night=night_choices)
    async def import_command(
        self, interaction: discord.Interaction[Any], night: str, export: discord.Attachment
    ) -> None:
        await self.run_import(interaction, night, export)

    async def resolve_night(self, typed: str) -> tuple[str, str] | None:
        return await resolve_night(self.hub, typed)

    @group.command(name="roster", description="Load an assignment sheet's roster from a Raid-Helper export")
    @app_commands.describe(
        night="The raid night the sheet is for",
        sheet="The assignment sheet's number, shown on the hub",
        export="The file Raid-Helper exported",
    )
    @app_commands.autocomplete(night=night_choices)
    async def roster_command(
        self,
        interaction: discord.Interaction[Any],
        night: str,
        sheet: app_commands.Range[int, 1],
        export: discord.Attachment,
    ) -> None:
        await self.run_roster(interaction, night, sheet, export)

    async def _export_and_night(
        self, interaction: Any, night: str, export: Any
    ) -> tuple[dict[str, Any], str, str] | None:
        """The export and the night's (id, name), having told the officer what is wrong when either cannot be read."""
        if export.size > MAX_EXPORT_BYTES:
            await interaction.response.send_message("That file is too big to be a Raid-Helper export.", ephemeral=True)
            return None
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            raw = await export.read()
        except discord.HTTPException as e:
            log.warning("cannot download a Raid-Helper export from Discord: %s", e)
            await interaction.followup.send("Discord would not hand over the file. Attach it again.", ephemeral=True)
            return None
        data = read_export(raw)
        if data is None:
            await interaction.followup.send("That file is not a Raid-Helper export (it is not JSON).", ephemeral=True)
            return None
        try:
            found = await self.resolve_night(night)
        except NightsUnavailable:
            log.error("cannot read the raid nights from the hub at %s", self.hub.base_url)
            await interaction.followup.send("The hub is not answering. Try again in a minute.", ephemeral=True)
            return None
        if found is None:
            await interaction.followup.send(
                f"There is no raid night called {night[:40]}. Pick one from the list.", ephemeral=True
            )
            return None
        return data, *found

    async def run_roster(self, interaction: Any, night: str, sheet: int, export: Any) -> None:
        read = await self._export_and_night(interaction, night, export)
        if read is None:
            return
        data, day, name = read
        try:
            response = await self.hub.assignment_roster(day, sheet, interaction.user.id, data)
        except httpx.HTTPError as e:
            log.error("cannot reach the hub at %s for an assignment roster: %s", self.hub.base_url, e)
            await interaction.followup.send("The hub is not answering. Try again in a minute.", ephemeral=True)
            return
        if response.status_code == 404:
            await interaction.followup.send(f"{name} has no assignment sheet {sheet}.", ephemeral=True)
        elif response.status_code != 200:
            await interaction.followup.send(refusal(response), ephemeral=True)
        else:
            await interaction.followup.send(roster_summary(name, response.json()), ephemeral=True)

    async def run_import(self, interaction: Any, night: str, export: Any) -> None:
        read = await self._export_and_night(interaction, night, export)
        if read is None:
            return
        data, day, name = read
        try:
            response = await self.hub.import_raid_helper(day, interaction.user.id, data)
        except httpx.HTTPError as e:
            log.error("cannot reach the hub at %s for a Raid-Helper import: %s", self.hub.base_url, e)
            await interaction.followup.send("The hub is not answering. Try again in a minute.", ephemeral=True)
            return
        if response.status_code != 200:
            await interaction.followup.send(refusal(response), ephemeral=True)
            return
        await interaction.followup.send(import_summary(name, response.json()), ephemeral=True)
