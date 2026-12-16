"""Everything a request needs, built once at startup. Tests build their own with fakes."""

from __future__ import annotations

import time
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import httpx
from hub_db import CredentialCipher
from redis.asyncio import Redis
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from toads_api.absences.raid_helper import RaidHelperSync
from toads_api.absences.service import AbsenceService
from toads_api.absences.sql import SqlAbsenceRepository
from toads_api.account.service import AccountService
from toads_api.account.sql import SqlAccountRepository
from toads_api.assignments.service import AssignmentService
from toads_api.assignments.sql import SqlAssignmentRepository
from toads_api.awards.service import AwardService
from toads_api.awards.sql import SqlAwardRepository
from toads_api.bank.client import BankClient
from toads_api.bank.events import BankEvents
from toads_api.bank_desk.service import BankDeskService
from toads_api.bank_desk.sql import SqlBankDeskRepository
from toads_api.bank_grants.service import BankGrantService
from toads_api.bank_grants.sql import SqlBankGrantRepository
from toads_api.bots.bridge import BotBridge, InMemoryBridgeStore
from toads_api.characters import CharacterDirectory, SqlCharacters
from toads_api.community.config import CommunityConfig
from toads_api.community.service import CommunityService, RaidDayDirectory
from toads_api.community.sql_repository import SqlCommunityRepository
from toads_api.comps.service import CompService
from toads_api.comps.sql import SqlCompRepository
from toads_api.crafts.service import CraftService
from toads_api.crafts.sql import SqlCraftRepository
from toads_api.discord_api import DiscordAPI, HttpDiscord, MismatchedDiscordApplicationError
from toads_api.gallery.service import GalleryService
from toads_api.gallery.sql import SqlGalleryRepository
from toads_api.gallery.twitch import TwitchLive
from toads_api.home.badges import BadgeService
from toads_api.home.characters import CharacterPageService
from toads_api.home.next_raid import NextRaidService, RaidSlot, parse_start
from toads_api.home.performance import PerformanceService
from toads_api.home.service import HomeService
from toads_api.home.sql import SqlHomeRepository
from toads_api.logs.service import LogService
from toads_api.logs.sql import SqlLogRepository
from toads_api.loot.catalogue import bundled as bundled_items
from toads_api.loot.service import LootService
from toads_api.loot.sql import SqlLootRepository
from toads_api.notify import Notifier, RedisOutbox
from toads_api.officer_board.service import OfficerBoardService
from toads_api.officer_board.sql import SqlBoardRepository
from toads_api.officer_grants.service import NO_STANDING, OfficerGrantService
from toads_api.officer_grants.sql import SqlOfficerGrantRepository
from toads_api.professions.service import ProfessionService
from toads_api.professions.sql import SqlProfessionRepository
from toads_api.raid_helper_api import HttpRaidHelper, RaidHelperAPI
from toads_api.raid_sheets.config import RaidSheetsConfig
from toads_api.raid_sheets.dates import weekday_named
from toads_api.raid_sheets.service import RaidSheetService
from toads_api.raid_sheets.sql import SqlSheetRepository
from toads_api.rbac import Principal
from toads_api.rbac.config import RaidDaysConfig
from toads_api.reference.login import WclLogin
from toads_api.reference.queue import RqEnqueue
from toads_api.reference.service import ReferenceService
from toads_api.reference.sql import SqlReferenceRepository
from toads_api.role_badges.service import RoleBadgeService
from toads_api.role_badges.sql import SqlRoleBadgeRepository
from toads_api.sessions import SessionStore
from toads_api.settings import Settings
from toads_api.sign_ins.service import SignInService
from toads_api.sign_ins.sql import SqlSignInRepository
from toads_api.strategy.service import StrategyService
from toads_api.strategy.sql import SqlStrategyRepository


@dataclass
class Services:
    settings: Settings
    raid_days: RaidDaysConfig
    redis: Redis
    discord: DiscordAPI
    db: sessionmaker[Session]
    characters: CharacterDirectory
    notifier: Notifier
    clock: Callable[[], float] = time.time
    http: httpx.AsyncClient | None = None
    # Raid-Helper's API (docs/absences.md "Raid-Helper"). None: built from TOADS_RAID_HELPER_API_KEY when that is set.
    raid_helper_api: RaidHelperAPI | None = None
    sessions: SessionStore = field(init=False)
    community: CommunityService = field(init=False)
    account: AccountService = field(init=False)
    awards: AwardService = field(init=False)
    absences: AbsenceService = field(init=False)
    # Signs off a night's absences on its Raid-Helper event.
    raid_helper: RaidHelperSync = field(init=False)
    sign_ins: SignInService = field(init=False)
    logs: LogService = field(init=False)
    role_badges: RoleBadgeService = field(init=False)
    comps: CompService = field(init=False)
    professions: ProfessionService = field(init=False)
    # Crafter Corner: the items members say they can craft (docs/crafters.md).
    crafts: CraftService = field(init=False)
    officer_board: OfficerBoardService = field(init=False)
    # Each night's loot list: big-ticket items and who is in line for them (docs/loot.md).
    loot: LootService = field(init=False)
    # Each night's raid assignment sheets (docs/assignments.md).
    assignments: AssignmentService = field(init=False)
    # Raid strategy docs: one pinned Google Doc per raid, and the raid each night is running (docs/strategy.md).
    strategy: StrategyService = field(init=False)
    home: HomeService = field(init=False)
    performance: PerformanceService = field(init=False)
    badges: BadgeService = field(init=False)
    character_pages: CharacterPageService = field(init=False)
    next_raid: NextRaidService = field(init=False)
    raid_sheets: RaidSheetService = field(init=False)
    reference: ReferenceService = field(init=False)
    wcl_login: WclLogin = field(init=False)
    bots: BotBridge = field(init=False)
    # The guild bank (docs/bank.md): None until TOADS_BANK_URL and TOADS_BANK_SERVICE_TOKEN are set.
    bank: BankClient | None = field(init=False)
    bank_events: BankEvents = field(init=False)
    # Who besides officers may import bank snapshots or run the request queue (docs/bank.md "Grants").
    bank_grants: BankGrantService = field(init=False)
    # Officer powers a super admin gave a member on top of their Discord roles (docs/admin.md "Officer grants").
    officer_grants: OfficerGrantService = field(init=False)
    # Item requests members send from Discord or the site, and officers' answers (docs/bank-desk.md).
    bank_desk: BankDeskService = field(init=False)
    # The Highlights page's photos, photo of the week and live streams (docs/highlights.md).
    gallery: GalleryService = field(init=False)

    def principal_for(
        self,
        member_id: int,
        role_ids: Collection[int],
        display_name: str = "",
        discord_user_id: int | None = None,
        discord_username: str = "",
    ) -> Principal:
        """A member's hub roles from their Discord roles: raid_days.yaml, plus the roles a super admin tied to each
        night's badges on the Admin page, which make their holders that night's raiders or officers, plus the officer
        grants a super admin gave them there (docs/admin.md). Both are read on every call, so a revoke counts at
        once."""
        raiders, officers = self.role_badges.night_badge_roles((d.id, d.name) for d in self.raid_days.raid_days)
        granted = NO_STANDING if discord_user_id is None else self.officer_grants.standing(discord_user_id)
        return self.raid_days.principal_for(
            member_id,
            set(role_ids),
            display_name,
            discord_user_id,
            discord_username,
            night_roles=raiders,
            night_officer_roles=officers,
            officer_days=granted.days,
            granted_global_officer=granted.global_officer,
        )

    def __post_init__(self) -> None:
        # Two-way Discord bots (docs/bots.md). In memory until the bridge has a table: a restart drops queued actions.
        self.bots = BotBridge(InMemoryBridgeStore(), clock=lambda: self.clock())
        self.bank = None
        if self.settings.bank_url and self.settings.bank_service_token.get_secret_value():
            if self.http is None:
                self.http = httpx.AsyncClient(timeout=10.0)
            self.bank = BankClient(self.http, self.settings.bank_url, self.settings.bank_service_token)
        self.bank_events = BankEvents(
            self.bots,
            bank_channel=self.settings.bank_channel_id,
            fallback_channel=self.settings.bank_fallback_channel_id,
            day_channels={
                d.id: channel for d in self.raid_days.raid_days if (channel := d.channels.bank_requests) is not None
            },
        )
        self.bank_grants = BankGrantService(
            SqlBankGrantRepository(self.db),
            (d.id for d in self.raid_days.raid_days),
            clock=lambda: datetime.fromtimestamp(self.clock(), UTC),
        )
        self.officer_grants = OfficerGrantService(
            SqlOfficerGrantRepository(self.db), (d.id for d in self.raid_days.raid_days)
        )
        self.bank_desk = BankDeskService(
            SqlBankDeskRepository(self.db), clock=lambda: datetime.fromtimestamp(self.clock(), UTC)
        )
        twitch_secret = self.settings.twitch_client_secret.get_secret_value()
        self.gallery = GalleryService(
            SqlGalleryRepository(self.db),
            clock=lambda: datetime.fromtimestamp(self.clock(), UTC),
            live=TwitchLive(self.settings.twitch_client_id, twitch_secret)
            if self.settings.twitch_client_id and twitch_secret
            else None,
        )
        cipher = CredentialCipher.from_setting(self.settings.credentials_keys.get_secret_value())
        self.account = AccountService(SqlAccountRepository(self.db, cipher))
        self.awards = AwardService(SqlAwardRepository(self.db), self.account.shown_names)
        self.role_badges = RoleBadgeService(SqlRoleBadgeRepository(self.db))
        self.comps = CompService(SqlCompRepository(self.db), self.account.shown_names)
        self.professions = ProfessionService(SqlProfessionRepository(self.db), self.account.shown_names)
        self.crafts = CraftService(
            SqlCraftRepository(self.db), SqlProfessionRepository(self.db), bundled_items, self.account.shown_names
        )
        guild_time = ZoneInfo(self.raid_days.timezone)
        self.officer_board = OfficerBoardService(
            SqlBoardRepository(self.db),
            self.account.shown_names,
            today=lambda: datetime.fromtimestamp(self.clock(), guild_time).date(),
        )
        self.loot = LootService(
            SqlLootRepository(self.db),
            bundled_items,
            self.account.shown_names,
            roster=lambda day: [e.member_id for e in self.comps.pool(day)],
            clock=lambda: datetime.fromtimestamp(self.clock(), UTC),
        )
        self.assignments = AssignmentService(
            SqlAssignmentRepository(self.db),
            self.account.shown_names,
            clock=lambda: datetime.fromtimestamp(self.clock(), UTC),
        )
        self.strategy = StrategyService(SqlStrategyRepository(self.db), self.account.shown_names)
        sheets_config = RaidSheetsConfig.load(self.settings.raid_sheets_config)
        # Each raid day's weekday (0 is Monday): `weekdays` in raid_sheets.yaml, else the weekday its name says.
        weekdays = {
            d.id: day
            for d in self.raid_days.raid_days
            if (day := sheets_config.weekdays.get(d.id, weekday_named(d.name))) is not None
        }
        home_repo = SqlHomeRepository(self.db)
        self.home = HomeService(home_repo, weekdays)
        self.performance = PerformanceService(home_repo)
        self.badges = BadgeService(home_repo)
        self.character_pages = CharacterPageService(home_repo)
        self.wcl_login = WclLogin(self.settings, self.redis, self.http)
        self.reference = ReferenceService(
            SqlReferenceRepository(self.db, cipher),
            RqEnqueue(self.settings.redis_url),
            configured=self.wcl_login.configured,
        )
        self.sessions = SessionStore(
            self.redis, session_ttl=self.settings.session_ttl_seconds, login_ttl=self.settings.login_ttl_seconds
        )
        self.community = CommunityService(
            repo=SqlCommunityRepository(self.db, shown_names=self.account.shown_names),
            config=CommunityConfig.load(self.settings.community_config),
            raid_days=RaidDayDirectory(
                day_ids=frozenset(d.id for d in self.raid_days.raid_days),
                global_officer_roles=tuple(self.raid_days.global_officer_roles),
                officer_roles={d.id: tuple(d.officer_roles) for d in self.raid_days.raid_days},
                day_names={d.id: d.name for d in self.raid_days.raid_days},
                badge_officer_roles=lambda: self.role_badges.night_officer_roles(
                    (d.id, d.name) for d in self.raid_days.raid_days
                ),
                raider_roles={d.id: tuple(d.raider_roles) for d in self.raid_days.raid_days},
                badge_raider_roles=lambda: self.role_badges.night_roles(
                    (d.id, d.name) for d in self.raid_days.raid_days
                ),
            ),
        )

        zone = ZoneInfo(self.raid_days.timezone)
        self.absences = AbsenceService(
            SqlAbsenceRepository(self.db),
            self.account.shown_names,
            weekdays,
            today=lambda: datetime.fromtimestamp(self.clock(), zone).date(),
            on_team=lambda day: [e.member_id for e in self.comps.pool(day)],
        )
        raid_helper_key = self.settings.raid_helper_api_key
        if self.raid_helper_api is None and raid_helper_key.get_secret_value():
            if self.http is None:
                self.http = httpx.AsyncClient(timeout=10.0)
            self.raid_helper_api = HttpRaidHelper(self.http, raid_helper_key, self.settings.raid_helper_api_base)
        self.raid_helper = RaidHelperSync(
            self.absences,
            self.raid_helper_api,
            self.account.discord_ids,
            weekdays,
            {d.id: d.name for d in self.raid_days.raid_days},
            guild_id=self.settings.discord_guild_id,
            zone=zone,
            now=lambda: datetime.fromtimestamp(self.clock(), UTC),
        )
        self.sign_ins = SignInService(
            SqlSignInRepository(self.db),
            self.account.shown_names,
            zone,
            today=lambda: datetime.fromtimestamp(self.clock(), zone).date(),
        )
        self.logs = LogService(SqlLogRepository(self.db), weekdays)
        self.raid_sheets = RaidSheetService(repo=SqlSheetRepository(self.db), config=sheets_config, weekdays=weekdays)
        self.next_raid = NextRaidService(
            self.discord.scheduled_events,
            guild_id=self.settings.discord_guild_id,
            slots=[
                RaidSlot(d.id, d.name, weekdays[d.id], parse_start(d.start_time) if d.start_time else None)
                for d in self.raid_days.raid_days
                if d.id in weekdays
            ],
            timezone=ZoneInfo(self.raid_days.timezone),
            clock=lambda: self.clock(),
        )

    async def verify_discord_application(self) -> None:
        """REQ-HUB-AUTH-003: refuse to start when the client id and the bot token are from different applications."""
        app_id = await self.discord.bot_application_id()
        if app_id != self.settings.discord_client_id.strip():
            raise MismatchedDiscordApplicationError(self.settings.discord_client_id, app_id)

    async def verify_discord_roles(self) -> None:
        """REQ-HUB-DAY-022: raise UnknownDiscordRoleError when the raid-day config names a role the server lacks."""
        self.raid_days.check_roles_exist(await self.discord.guild_role_ids())

    async def aclose(self) -> None:
        if self.http is not None:
            await self.http.aclose()
        await self.redis.aclose()


def build_services(settings: Settings) -> Services:
    http = httpx.AsyncClient(timeout=10.0)
    redis = Redis.from_url(settings.redis_url)
    engine = create_engine(settings.database_url.get_secret_value(), pool_pre_ping=True)
    db = sessionmaker(engine, expire_on_commit=False)
    return Services(
        settings=settings,
        raid_days=RaidDaysConfig.load(settings.raid_days_config),
        redis=redis,
        discord=HttpDiscord(
            http,
            api_base=settings.discord_api_base,
            client_id=settings.discord_client_id,
            client_secret=settings.discord_client_secret,
            bot_token=settings.discord_bot_token,
            redirect_uri=settings.discord_redirect_uri,
            guild_id=settings.discord_guild_id,
        ),
        db=db,
        characters=SqlCharacters(db),
        notifier=RedisOutbox(redis),
        http=http,
    )
