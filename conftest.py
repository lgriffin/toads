"""Shared fixtures: a full hub API wired to the fake Discord server, fakeredis and in-memory SQLite.

No network and no real Discord credentials: the API's Discord client talks to
`toads_api.testing.fake_discord` through an httpx ASGI transport.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from fakeredis import FakeAsyncRedis
from fastapi.testclient import TestClient
from hub_db import Base, CredentialCipher
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool, StaticPool
from toads_api.characters import InMemoryCharacters
from toads_api.discord_api import HttpDiscord
from toads_api.main import create_app
from toads_api.notify import RedisOutbox
from toads_api.rbac.config import RaidDaysConfig
from toads_api.services import Services
from toads_api.sessions import SESSION_COOKIE
from toads_api.settings import Settings
from toads_api.testing.fake_discord import FakeDiscordState, FakeUser, create_fake_discord
from toads_api.testing.fake_raid_helper import FakeRaidHelper

HUB = "https://hub.test"
DISCORD = "https://discord.test"
GUILD_ID = 77

# Role ids: Wednesday trial/raider/officer 10/11/12, Sunday 20/21/22, global officer 900.
ROLES = {
    ("wed", "trial"): 10,
    ("wed", "raider"): 11,
    ("wed", "officer"): 12,
    ("thu", "trial"): 30,
    ("thu", "raider"): 31,
    ("thu", "officer"): 32,
    ("sun", "trial"): 20,
    ("sun", "raider"): 21,
    ("sun", "officer"): 22,
    ("global", "officer"): 900,
}
RAID_DAYS = RaidDaysConfig.model_validate(
    {
        "global_officer_roles": [900],
        "raid_days": [
            {
                "id": "wed",
                "name": "Wednesday",
                "start_time": "19:30",
                "trial_roles": [10],
                "raider_roles": [11],
                "officer_roles": [12],
            },
            {"id": "thu", "name": "Thursday", "trial_roles": [30], "raider_roles": [31], "officer_roles": [32]},
            {"id": "sun", "name": "Sunday", "trial_roles": [20], "raider_roles": [21], "officer_roles": [22]},
        ],
    }
)


CREDENTIALS_KEY = CredentialCipher.generate_key()


def make_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "database_url": "sqlite://",
        "redis_url": "redis://fake",
        "discord_client_id": "toads-dev",
        "discord_client_secret": "replace-me",
        "discord_bot_token": "replace-me",
        "discord_guild_id": GUILD_ID,
        "discord_redirect_uri": f"{HUB}/auth/callback",
        "discord_authorize_url": f"{DISCORD}/oauth2/authorize",
        "discord_api_base": f"{DISCORD}/api/v10",
        "public_base_url": HUB,
        "raid_days_config": Path("unused.yaml"),
        "hub_service_token": "test-service-token",
        "community_config": Path("unused-community.yaml"),
        # Generated per run: a key written out in the repo would trip the secret scanners.
        "credentials_keys": CREDENTIALS_KEY,
    }
    values.update(overrides)
    return Settings(**values)


class Hub:
    """The API under test plus handles on every fake behind it."""

    def __init__(self, raid_days: RaidDaysConfig = RAID_DAYS) -> None:
        self.now = 1_000_000.0
        self.fake = FakeDiscordState(guild_id=GUILD_ID, guild_roles=set(ROLES.values()))
        self.fake_app = create_fake_discord(self.fake)
        self.discord = TestClient(self.fake_app, base_url=DISCORD)
        self.characters = InMemoryCharacters({1: "Hopscotch", 2: "Ribbit", 3: "Croak", 4: "Höpscotch"})
        self.engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.db: sessionmaker[Session] = sessionmaker(self.engine, expire_on_commit=False)
        self.redis = FakeAsyncRedis()
        self.raid_helper = FakeRaidHelper()
        settings = make_settings()
        http = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.fake_app))
        self.services = Services(
            settings=settings,
            raid_days=raid_days,
            redis=self.redis,
            discord=HttpDiscord(
                http,
                api_base=settings.discord_api_base,
                client_id=settings.discord_client_id,
                client_secret=settings.discord_client_secret,
                bot_token=settings.discord_bot_token,
                redirect_uri=settings.discord_redirect_uri,
                guild_id=GUILD_ID,
            ),
            db=self.db,
            characters=self.characters,
            notifier=RedisOutbox(self.redis),
            clock=lambda: self.now,
            http=http,
            raid_helper_api=self.raid_helper,
        )
        self.app = create_app(self.services)
        self.client = TestClient(self.app, base_url=HUB)
        self._next_user = 5000

    # --- people -----------------------------------------------------------------------------------

    def user(self, *roles: tuple[str, str], nick: str | None = None, in_guild: bool = True) -> FakeUser:
        self._next_user += 1
        return self.fake.add_user(
            FakeUser(
                self._next_user,
                f"user{self._next_user}",
                nick=nick,
                roles={ROLES[r] for r in roles},
                in_guild=in_guild,
            )
        )

    def start_login(self) -> httpx.Response:
        return self.client.get("/auth/login", follow_redirects=False)

    def authorize(self, login: httpx.Response, user: FakeUser) -> str:
        """Follow /auth/login's redirect through the fake Discord; returns the callback URL it sends back."""
        location = login.headers["location"]
        assert location.startswith(f"{DISCORD}/oauth2/authorize?")
        r = self.discord.get(f"{location.removeprefix(DISCORD)}&login_as={user.user_id}", follow_redirects=False)
        assert r.status_code == 302, r.text
        return r.headers["location"]

    def callback(self, url: str) -> httpx.Response:
        return self.client.get(url.removeprefix(HUB), follow_redirects=False)

    def login(self, user: FakeUser) -> str:
        """Full sign-in; returns the session id and leaves the client's cookie jar empty."""
        r = self.callback(self.authorize(self.start_login(), user))
        assert r.status_code == 303, r.text
        session_id = r.cookies[SESSION_COOKIE]
        self.client.cookies.clear()
        return session_id

    def as_(self, session_id: str | None) -> dict[str, str]:
        return {"cookie": f"{SESSION_COOKIE}={session_id}"} if session_id else {}

    def get(self, path: str, session_id: str | None) -> httpx.Response:
        return self.client.get(path, headers=self.as_(session_id))

    def post(self, path: str, session_id: str | None, json: object = None) -> httpx.Response:
        return self.client.post(path, headers=self.as_(session_id), json=json)

    def put(self, path: str, session_id: str | None, json: object = None) -> httpx.Response:
        return self.client.put(path, headers=self.as_(session_id), json=json)

    def delete(self, path: str, session_id: str | None) -> httpx.Response:
        return self.client.delete(path, headers=self.as_(session_id))

    def pass_time(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def hub() -> Iterator[Hub]:
    h = Hub()
    with h.client:
        yield h


def community_client(
    service: object,
    principal: object = None,
    *,
    token: str | None = None,
    raise_server_exceptions: bool = True,
    left_discord: frozenset[int] = frozenset(),
) -> TestClient:
    """The real API with its community service swapped for `service`, signed in as `principal` (None: anonymous).

    `token` replaces the bot's service token. The demo guild's members are in the fake Discord server, apart from the
    Discord user ids in `left_discord`. Skips the lifespan: the fakes need no startup checks here.
    """
    from toads_api.community.demo import MEMBERS
    from toads_api.community.deps import get_service
    from toads_api.rbac.deps import get_principal

    h = Hub()
    for card in MEMBERS.values():
        h.fake.add_user(
            FakeUser(
                user_id=card.discord_user_id,
                username=card.display_name.lower(),
                in_guild=card.discord_user_id not in left_discord,
            )
        )
    if token is not None:
        h.services.settings = make_settings(hub_service_token=token)
    h.app.state.services = h.services
    h.app.dependency_overrides[get_service] = lambda: service
    if principal is not None:

        async def _p() -> object:
            return principal

        h.app.dependency_overrides[get_principal] = _p
    return TestClient(h.app, raise_server_exceptions=raise_server_exceptions)


def pytest_xdist_auto_num_workers(config: pytest.Config) -> int | None:
    """`-n auto` runs serially against TOADS_TEST_DATABASE_URL: every SQL test rebuilds that one database's schema."""
    import os

    return 0 if os.environ.get("TOADS_TEST_DATABASE_URL") else None


def sql_community_repository() -> object:
    """A SqlCommunityRepository on a fresh database that knows the demo guild's members.

    In-memory SQLite by default. With TOADS_TEST_DATABASE_URL set (CI's postgres job), a real Postgres database is
    wiped and rebuilt through the Alembic migrations, so the migrations and the repository are checked together.
    """
    import os

    from hub_db import Member
    from hub_db.migrate import upgrade
    from sqlalchemy import text
    from toads_api.community.demo import DEMO_PROGRESSION, MEMBERS
    from toads_api.community.sql_repository import SqlCommunityRepository

    url = os.environ.get("TOADS_TEST_DATABASE_URL")
    if url:
        engine = create_engine(url, poolclass=NullPool)  # one database, many tests: hold no idle connections
        with engine.begin() as conn:
            conn.execute(text("DROP SCHEMA public CASCADE"))
            conn.execute(text("CREATE SCHEMA public"))
        upgrade(url)
    else:
        engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        Base.metadata.create_all(engine)
    db: sessionmaker[Session] = sessionmaker(engine, expire_on_commit=False)
    with db.begin() as s:
        for member_id, card in MEMBERS.items():
            s.add(Member(id=member_id, discord_user_id=card.discord_user_id, display_name=card.display_name))
    return SqlCommunityRepository(db, progression_list=list(DEMO_PROGRESSION))


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--scenario-bindings",
        metavar="PATH",
        help="write the feature scenarios the collected tests bind to PATH as JSON (tests/test_requirements.py)",
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip @pending scenarios: `scenarios()` binds them too, and one with no steps would pass while checking nothing.

    With --scenario-bindings, also write each bound scenario's title, tags and step count.
    """
    bindings = []
    for item in items:
        scenario = getattr(getattr(item, "obj", None), "__scenario__", None)
        if scenario is None:
            continue
        if "pending" in scenario.tags:
            item.add_marker(pytest.mark.skip(reason="pending: written ahead of its code"))
        bindings.append(
            {
                "name": scenario.name,
                "tags": sorted(scenario.tags),
                "steps": len(scenario.steps),
            }
        )
    path = config.getoption("--scenario-bindings")
    if path:
        Path(path).write_text(json.dumps(bindings), encoding="utf-8")
