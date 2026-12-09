"""`/postassigns`: an officer posts one of their raid night's assignment sheets in the channel they are in, as the
picture the hub draws of it (docs/assignments.md "Posting to Discord").

The bot only carries the picture. The hub decides who may post: it reads the sender's roles from Discord and draws a
sheet only for that night's officers, global officers and super admins.
"""

from __future__ import annotations

import io
import logging
from typing import Any

import discord
import httpx
from discord import app_commands
from discord.ext import commands

from toads_bot.cogs.raid_helper import NightsUnavailable, night_choices, resolve_night
from toads_bot.hub import HubClient

log = logging.getLogger(__name__)

REFUSALS = {
    401: (
        "The hub did not accept the Toad Bot's call. Tell a super admin: the bot and the API may hold different "
        "TOADS_HUB_SERVICE_TOKEN values, or the API is older than the bot."
    ),
    403: "Only that night's officers can post its assignments.",
    503: "Discord is not answering the hub right now. Try again in a minute.",
}


def sheet_choices(answer: dict[str, Any], current: str) -> list[app_commands.Choice[int]]:
    """The night's sheets matching what has been typed (number or title), newest first, as "12 · Molten Core"."""
    wanted = current.strip().casefold()
    choices = []
    for s in answer.get("sheets") or []:
        label = f"{s['id']} · {s['title']}"[:100]
        if wanted in label.casefold():
            choices.append(app_commands.Choice(name=label, value=int(s["id"])))
    return choices[:25]


def caption(night: str, sheet: dict[str, Any]) -> str:
    return f"**{sheet['title']}**: {night}'s assignments"[:2000]


class Assignments(commands.Cog):
    def __init__(self, hub: HubClient) -> None:
        self.hub = hub

    async def night_choices(
        self, interaction: discord.Interaction[Any], current: str
    ) -> list[app_commands.Choice[str]]:
        return await night_choices(self.hub, current)

    async def sheet_choices(
        self, interaction: discord.Interaction[Any], current: str
    ) -> list[app_commands.Choice[int]]:
        night = getattr(interaction.namespace, "night", None)
        if not night:
            return []
        try:
            found = await resolve_night(self.hub, str(night))
            if found is None:
                return []
            response = await self.hub.assignment_sheets(found[0], interaction.user.id)
            return sheet_choices(response.json(), current) if response.status_code == 200 else []
        except (NightsUnavailable, httpx.HTTPError, ValueError, KeyError, TypeError):
            return []

    @app_commands.command(name="postassigns", description="Post a raid night's assignment sheet here as a picture")
    @app_commands.describe(night="The raid night", sheet="The assignment sheet's number, shown on the hub")
    @app_commands.autocomplete(night=night_choices)
    @app_commands.autocomplete(sheet=sheet_choices)
    async def post_command(
        self, interaction: discord.Interaction[Any], night: str, sheet: app_commands.Range[int, 1]
    ) -> None:
        await self.run_post(interaction, night, sheet)

    async def _find(self, interaction: Any, night: str, sheet: int) -> tuple[str, dict[str, Any], bytes] | None:
        """The night's name, the sheet and its picture, having told the officer why when any of them cannot be had."""
        try:
            found = await resolve_night(self.hub, night)
        except NightsUnavailable:
            await interaction.followup.send("The hub is not answering. Try again in a minute.", ephemeral=True)
            return None
        if found is None:
            await interaction.followup.send(
                f"There is no raid night called {night[:40]}. Pick one from the list.", ephemeral=True
            )
            return None
        day, name = found
        try:
            listed = await self.hub.assignment_sheets(day, interaction.user.id)
            if listed.status_code != 200:
                await interaction.followup.send(REFUSALS.get(listed.status_code, "The hub refused."), ephemeral=True)
                return None
            match = next((s for s in listed.json().get("sheets", []) if s.get("id") == sheet), None)
            if match is None:
                await interaction.followup.send(f"{name} has no assignment sheet {sheet}.", ephemeral=True)
                return None
            picture = await self.hub.assignment_image(day, sheet, interaction.user.id)
        except (httpx.HTTPError, ValueError) as e:
            log.error("cannot reach the hub at %s for an assignment sheet: %s", self.hub.base_url, e)
            await interaction.followup.send("The hub is not answering. Try again in a minute.", ephemeral=True)
            return None
        if picture.status_code != 200:
            await interaction.followup.send(REFUSALS.get(picture.status_code, "The hub refused."), ephemeral=True)
            return None
        return name, match, picture.content

    async def run_post(self, interaction: Any, night: str, sheet: int) -> None:
        # Ephemeral first, so a refusal is seen by the officer alone. The sheet then goes out as a second, public
        # reply to the command: an interaction's own replies need no channel permission, so it posts wherever it runs.
        await interaction.response.defer(ephemeral=True, thinking=True)
        found = await self._find(interaction, night, sheet)
        if found is None:
            return
        name, match, png = found
        await interaction.followup.send(f"Posting {name}'s sheet {sheet}.", ephemeral=True)
        file = discord.File(io.BytesIO(png), filename=f"assignments-{sheet}.png")
        try:
            # The title is an officer's free text: it may not ping @everyone, a role or a member.
            await interaction.followup.send(
                content=caption(name, match), file=file, allowed_mentions=discord.AllowedMentions.none()
            )
        except discord.HTTPException as e:
            log.warning("cannot post assignment sheet %s in channel %s: %s", sheet, interaction.channel_id, e)
            await interaction.followup.send(
                "Discord would not take the picture. Try again in a minute.", ephemeral=True
            )
