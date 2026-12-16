"""Environment-only configuration. A missing variable stops startup before any port opens (REQ-DEV-CFG-001)."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TOADS_", extra="ignore")

    database_url: SecretStr
    redis_url: str
    # Client id, secret and bot token all come from the one hub application (the Toad Bot's); startup checks the token
    # belongs to this client id (REQ-HUB-AUTH-003).
    discord_client_id: str
    discord_client_secret: SecretStr
    # Bot token: read the server's roles at startup (REQ-HUB-DAY-022) and members for the bank bot and applications.
    discord_bot_token: SecretStr
    discord_guild_id: int
    # Must match a redirect registered on the Discord application exactly.
    discord_redirect_uri: str
    # Browser-facing authorize page and server-side API base; the dev stack points both at the fake Discord.
    discord_authorize_url: str = "https://discord.com/oauth2/authorize"
    discord_api_base: str = "https://discord.com/api/v10"
    public_base_url: str
    raid_days_config: Path = Path("config/raid_days.yaml")
    # The bot's credential for the /api/bot/* routes. Shared with services/bot's TOADS_HUB_SERVICE_TOKEN.
    hub_service_token: SecretStr
    community_config: Path = Path("config/community.yaml")
    # Fernet keys (comma-separated, newest first) that encrypt members' own Warcraft Logs keys at rest. The worker
    # needs the same value to use them. Generate one with `just credentials-key`.
    credentials_keys: SecretStr
    # The CBA and RPB spreadsheets the worker imports (config/raid_sheets.example.yaml).
    raid_sheets_config: Path = Path("config/raid_sheets.yaml")
    # The Warcraft Logs application officers sign in through to connect the guild's dedicated account for reference
    # comparisons (the worker holds the same values as TOADS_WCL_CLIENT_ID/SECRET). Empty: the feature says so.
    wcl_client_id: str = ""
    wcl_client_secret: SecretStr = SecretStr("")
    wcl_site_url: str = "https://forever.warcraftlogs.com"
    # Must be registered on the Warcraft Logs client. Empty: {public_base_url}/api/reference/login/callback.
    wcl_redirect_uri: str = ""
    # The guild bank (docs/bank.md): toadsbank-api's base URL and the service token it shares with the hub, which also
    # authenticates ToadsBank's events to POST /api/bank/events. Either empty: the bank routes answer 503.
    bank_url: str = ""
    bank_service_token: SecretStr = SecretStr("")
    # The bank bot's own credential for acting as a member (X-Toads-Acting-Member on the bank routes). Kept apart from
    # hub_service_token, which the worker and other bots hold, so only the bank bot can act for members. Empty: no bot
    # can act for anyone.
    bank_bot_token: SecretStr = SecretStr("")
    # Where the bank bot posts accepted snapshots (a raid day's channels.bank_requests wins for that day's sources), and
    # where it says a manager could not be reached by DM. None: snapshot posts are skipped; fallbacks use the bank one.
    bank_channel_id: int | None = None
    bank_fallback_channel_id: int | None = None
    # Super admins (docs/admin.md): Discord user ids, comma-separated, above the global officers. Configuration only,
    # so nothing in the app can make someone one. Only they grant bank grants and mint officer tokens.
    super_admin_ids: str = Field(default="", pattern=r"^\s*(\d{1,20}\s*(,\s*\d{1,20}\s*)*)?$")
    # The break-glass admin (docs/admin.md): one Discord user id who is always a super admin, whatever their Discord
    # roles or TOADS_SUPER_ADMIN_IDS say. Shown on the bank page and in /api/session, and every change they make is
    # audit-logged as "break_glass". Empty: none.
    break_glass_admin_id: int | None = Field(default=None, gt=0)
    # A Twitch application (dev.twitch.tv/console, client credentials only) so the Highlights page shows a `/stream`
    # only while its channel is live (docs/highlights.md). Empty: streams show until ended or 12 hours pass.
    twitch_client_id: str = ""
    twitch_client_secret: SecretStr = SecretStr("")
    # Raid-Helper (docs/absences.md "Raid-Helper"): the server's API key from `/apikey` in Discord, so a night's
    # officers can sign off its absences on a Raid-Helper event. Empty: the officers' panel says it is not connected.
    raid_helper_api_key: SecretStr = SecretStr("")
    raid_helper_api_base: str = "https://raid-helper.xyz/api/v4"
    session_ttl_seconds: int = Field(default=7 * 24 * 3600, gt=0)
    # REQ-HUB-RBAC-002: Discord roles are re-read at least this often.
    role_refresh_seconds: int = Field(default=15 * 60, gt=0, le=15 * 60)
    # How long a started login (state + PKCE verifier) stays usable.
    login_ttl_seconds: int = Field(default=600, gt=0)

    def super_admins(self) -> frozenset[int]:
        return frozenset(int(part) for part in self.super_admin_ids.split(",") if part.strip())

    @field_validator("bank_channel_id", "bank_fallback_channel_id", "break_glass_admin_id", mode="before")
    @classmethod
    def _blank_is_none(cls, value: object) -> object:
        """An empty channel line in .env means no channel."""
        return None if isinstance(value, str) and not value.strip() else value
