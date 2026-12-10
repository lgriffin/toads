"""The fresh start for the logs (REQ-DEV-OPS-007): `toads-worker flush-logs` and the sync's TOADS_SYNC_SINCE.

The flush runs on wcl-store's own tables and hub-db's beside them, on SQLite here and, when TOADS_TEST_DATABASE_URL is
set, on Postgres as well (`scripts/dev.py postgres`).
"""

from __future__ import annotations

import os
import re
import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from hub_db import (
    AnalyzerHomePage,
    Base,
    CharacterClaim,
    ClaimStatus,
    LogIndex,
    LogRaid,
    Member,
    ReferenceComparison,
    ReferenceNight,
)
from pydantic import SecretStr
from pytest_bdd import given, scenario, then, when
from sqlalchemy import DefaultClause, Engine, MetaData, create_engine, event, func, insert, select, text
from sqlalchemy.pool import StaticPool
from toads_worker import flush, store
from toads_worker.jobs import sync
from toads_worker.settings import Settings
from wcl_store.postgres import schema as t

FEATURES = Path(__file__).resolve().parents[3] / "tests" / "features"
FRESH_START = date(2026, 12, 9)
OLD, NEW, REF = "oldRaid000000001", "newRaid000000009", "refRaid000000001"


def _sqlite() -> Engine:
    engine = create_engine("sqlite://", poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _connect(dbapi_conn: Any, _record: Any) -> None:
        # wcl-store's case-folding index uses Postgres's translate(); ON DELETE CASCADE needs foreign keys on.
        dbapi_conn.create_function("translate", 3, lambda s, a, b: s.translate(str.maketrans(a, b)), deterministic=True)
        dbapi_conn.execute("PRAGMA foreign_keys = ON")

    _sqlite_copy().create_all(engine)
    Base.metadata.create_all(engine)
    return engine


def _sqlite_copy() -> MetaData:
    """wcl-store's tables as SQLite can hold them: its Postgres-only defaults (now() AT TIME ZONE) become a constant.
    The flush reads the tables by name, so it runs on this copy as on the real schema."""
    copy = MetaData()
    for table in t.metadata.sorted_tables:
        made = table.to_metadata(copy)
        for column in made.columns:
            default = column.server_default
            if isinstance(default, DefaultClause) and not isinstance(default.arg, str):
                column.server_default = DefaultClause("")
    return copy


PG_URL = os.environ.get("TOADS_TEST_DATABASE_URL")


@pytest.fixture(params=["sqlite", "postgres"])
def engine(request: pytest.FixtureRequest) -> Iterator[Engine]:
    if request.param == "sqlite":
        yield _sqlite()
        return
    if not PG_URL:
        pytest.skip("set TOADS_TEST_DATABASE_URL to run against Postgres")
    schema = f"toads_test_{uuid.uuid4().hex[:12]}"
    admin = store.make_engine(PG_URL)
    with admin.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    sep = "&" if "?" in PG_URL else "?"
    url = f"{PG_URL}{sep}options=-csearch_path%3D{schema}"
    store.migrate(url)
    pg = store.make_engine(url)
    Base.metadata.create_all(pg)
    try:
        yield pg
    finally:
        pg.dispose()
        with admin.begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


def _raid(conn: Any, code: str, day: str, source: str = "guild") -> int:
    row = {"report_id": code, "title": code, "raid_date": f"{day} 19:30:00", "start_time": 0, "source": source}
    return int(conn.execute(insert(t.raids).values(**row).returning(t.raids.c.id)).scalar_one())


def _character(conn: Any, name: str) -> int:
    row = {"name": name, "player_class": "Mage", "first_seen": "", "last_seen": ""}
    return int(conn.execute(insert(t.characters).values(**row).returning(t.characters.c.id)).scalar_one())


def _played(conn: Any, character: int, raid: int) -> None:
    conn.execute(insert(t.dps_performance).values(character_id=character, raid_id=raid, role="ranged"))
    encounter = conn.execute(
        insert(t.encounters)
        .values(raid_id=raid, encounter_id=character, name="Boss", start_time=0, end_time=1, duration_ms=1)
        .returning(t.encounters.c.id)
    ).scalar_one()
    conn.execute(insert(t.encounter_performance).values(encounter_row_id=encounter, character_id=character))


def _seed(engine: Engine) -> dict[str, int]:
    """Raids from 1 and 9 December and another guild's, a claimed character who raided only on the 1st, an unclaimed
    one likewise, one who raided on the 9th, and the hub pages built from them."""
    with engine.begin() as conn:
        old, new, ref = (
            _raid(conn, OLD, "2026-12-01"),
            _raid(conn, NEW, "2026-12-09"),
            _raid(conn, REF, "2026-11-01", "reference"),
        )
        claimed, stray, regular, rival = (_character(conn, n) for n in ("Tadpole", "Stray", "Ribbit", "Rival"))
        for character, raid in ((claimed, old), (stray, old), (regular, old), (regular, new), (rival, ref)):
            _played(conn, character, raid)
        member = conn.execute(
            insert(Member.__table__)
            .values(discord_user_id=1, display_name="Tad", created_at=datetime.now(UTC))
            .returning(Member.__table__.c.id)
        ).scalar_one()
        conn.execute(
            insert(CharacterClaim.__table__).values(
                member_id=member, character_id=claimed, character_name="Tadpole", status=ClaimStatus.APPROVED.value,
                created_at=datetime.now(UTC),
            )
        )  # fmt: skip
        now = datetime.now(UTC)
        for code in (OLD, NEW):
            conn.execute(
                insert(LogRaid.__table__).values(report_id=code, raid_date="2026-12-01", summary={}, updated_at=now)
            )
        conn.execute(insert(LogIndex.__table__).values(id=1, generated_at="x", bosses=[], updated_at=now))
        conn.execute(
            insert(AnalyzerHomePage.__table__).values(id=1, version=1, generated_at="x", widgets=[], updated_at=now)
        )
        for guild in (OLD, NEW):
            conn.execute(
                insert(ReferenceComparison.__table__).values(
                    guild_report=guild, reference_report=REF, guild_title="", reference_title="", payload={},
                    generated_at="x", updated_at=now,
                )
            )  # fmt: skip
            conn.execute(
                insert(ReferenceNight.__table__).values(key=f"{guild}/{REF}", raid_day_id="wed", created_at=now)
            )
        conn.execute(insert(ReferenceNight.__table__).values(key=REF, raid_day_id="wed", created_at=now))
    return {"claimed": claimed, "stray": stray, "regular": regular, "rival": rival}


def _names(engine: Engine) -> set[str]:
    with engine.connect() as conn:
        return set(conn.scalars(select(t.characters.c.name)))


def _codes(engine: Engine, table: Any, column: Any) -> set[str]:
    with engine.connect() as conn:
        return set(conn.scalars(select(column)))


# ---------------------------------------------------------------- scenario


def _ops_scenario(number: int) -> Any:
    """Bind REQ-DEV-OPS-<nnn> from dev_ops.feature (the id is built, not written out)."""
    req_id = f"REQ-DEV-OPS-{number:03d}"
    for line in (FEATURES / "dev_ops.feature").read_text(encoding="utf-8").splitlines():
        m = re.match(rf"\s*Scenario: ({req_id} .*)$", line)
        if m:
            return scenario(str(FEATURES / "dev_ops.feature"), m.group(1))
    raise LookupError(req_id)


@_ops_scenario(7)
def test_flush_logs() -> None:
    pass


@pytest.fixture
def ops() -> dict[str, Any]:
    return {}


@given(
    "the guild's stored raids from 1 and 9 December, another guild's reference raid, and a claimed character who "
    "raided only on 1 December"
)
def seeded(ops: dict[str, Any]) -> None:
    ops["engine"] = _sqlite()
    _seed(ops["engine"])


@given("the fresh start is set to 9 December")
def fresh_start(ops: dict[str, Any]) -> None:
    ops["since"] = FRESH_START


@when("the flush runs without confirming")
def dry_run(ops: dict[str, Any]) -> None:
    ops["result"] = flush.flush_logs(ops["engine"], ops["since"], confirm=False)


@then("it counts 1 guild raid to delete and deletes nothing")
def counted(ops: dict[str, Any]) -> None:
    result = ops["result"]
    assert (result["dry_run"], result["guild_raids_removed"], result["guild_raids_kept"]) == (True, 1, 1)
    assert result["rows_removed"]["raids"] == 1
    assert result["rows_removed"]["characters"] == 1
    assert _codes(ops["engine"], t.raids, t.raids.c.report_id) == {OLD, NEW, REF}


@when("the flush runs confirmed")
def confirmed(ops: dict[str, Any]) -> None:
    ops["result"] = flush.flush_logs(ops["engine"], ops["since"], confirm=True)


@then(
    "the raid from 1 December, its rows and its Logs page are gone, and the raid from 9 December and the reference "
    "raid are kept"
)
def gone(ops: dict[str, Any]) -> None:
    engine = ops["engine"]
    assert ops["result"]["dry_run"] is False
    assert _codes(engine, t.raids, t.raids.c.report_id) == {NEW, REF}
    assert _codes(engine, LogRaid, LogRaid.report_id) == {NEW}
    assert _codes(engine, ReferenceComparison, ReferenceComparison.guild_report) == {NEW}
    assert _codes(engine, ReferenceNight, ReferenceNight.key) == {REF, f"{NEW}/{REF}"}
    with engine.connect() as conn:
        assert conn.scalar(select(func.count()).select_from(LogIndex)) == 0
        assert conn.scalar(select(func.count()).select_from(AnalyzerHomePage)) == 0
        # Two raids' rows are left: the 9th's and the reference raid's, encounters' children included.
        assert conn.scalar(select(func.count()).select_from(t.dps_performance)) == 2
        assert conn.scalar(select(func.count()).select_from(t.encounter_performance)) == 2


@then("the claimed character is kept and a character with no raids left that nobody holds is gone")
def characters_kept(ops: dict[str, Any]) -> None:
    assert _names(ops["engine"]) == {"Tadpole", "Ribbit", "Rival"}
    with ops["engine"].connect() as conn:
        assert conn.scalar(select(func.count()).select_from(CharacterClaim)) == 1
        assert conn.scalar(select(func.count()).select_from(Member)) == 1


@then("the sync skips a guild report from 1 December on Warcraft Logs")
def sync_skips() -> None:
    def ms(day: int) -> int:
        return int(datetime(2026, 12, day, 19, 30, tzinfo=UTC).timestamp() * 1000)

    reports = [{"code": "B", "start_time": ms(9)}, {"code": "A", "start_time": ms(1)}, {"code": "C"}]
    assert sync.since_cutoff(reports, FRESH_START) == ["B", "C"]
    assert sync.since_cutoff(reports, None) == ["B", "A", "C"]


# ---------------------------------------------------------------- both databases, and the command


def test_flush_on_each_database(engine: Engine) -> None:
    ids = _seed(engine)
    assert flush.flush_logs(engine, FRESH_START, confirm=False)["guild_raids_removed"] == 1
    assert len(_names(engine)) == 4
    result = flush.flush_logs(engine, FRESH_START, confirm=True)
    assert result["rows_removed"]["raids"] == 1
    assert _names(engine) == {"Tadpole", "Ribbit", "Rival"}
    assert ids["stray"] not in _codes(engine, t.characters, t.characters.c.id)
    # A second run finds nothing more to delete.
    assert flush.flush_logs(engine, FRESH_START, confirm=True)["rows_removed"] == {}


def test_flush_refuses_without_a_fresh_start_date() -> None:
    with pytest.raises(flush.FlushRefusedError, match="TOADS_SYNC_SINCE"):
        flush.flush_logs(_sqlite(), None, confirm=True)


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "database_url": SecretStr("sqlite://"),
        "redis_url": "redis://localhost",
        "wcl_client_id": "id",
        "wcl_client_secret": SecretStr("replace-me"),
        "wcl_guild_id": 1,
        "credentials_keys": SecretStr("replace-me"),
    }
    values.update(overrides)
    return Settings(**values)


def test_the_command_is_a_dry_run_unless_confirmed(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = _sqlite()
    _seed(engine)
    monkeypatch.setattr(store, "engine_for", lambda _url: engine)
    said: list[str] = []
    settings = _settings(sync_since=FRESH_START)

    assert flush.cli(settings, [], said.append) == 0
    assert '"dry_run": true' in said[0] and "--confirm" in said[1]
    assert len(_codes(engine, t.raids, t.raids.c.report_id)) == 3

    said.clear()
    assert flush.cli(settings, ["--confirm"], said.append) == 0
    assert '"dry_run": false' in said[0] and len(said) == 1
    assert _codes(engine, t.raids, t.raids.c.report_id) == {NEW, REF}

    assert flush.cli(settings, ["--yes"], said.append) == 64
    assert flush.cli(_settings(), [], said.append) == 78
    assert "TOADS_SYNC_SINCE" in said[-1]


class _Raids:
    """Two guild reports on Warcraft Logs, one from before the fresh start; records what the sync analyses."""

    def __init__(self) -> None:
        self.analysed: list[str] = []

    def guild_reports(self, guild_id: int) -> list[dict[str, Any]]:
        stamps = {"NEW": datetime(2026, 12, 9, 20, tzinfo=UTC), "OLD": datetime(2026, 11, 1, 20, tzinfo=UTC)}
        return [{"code": c, "start_time": int(s.timestamp() * 1000)} for c, s in stamps.items()]

    def imported_codes(self) -> set[str]:
        return set()

    def analyze_and_save(self, report_id: str, *, progress: Any = None) -> object:
        self.analysed.append(report_id)
        return object()


class _NoBudget:
    def read(self) -> None:
        return None


def test_the_sync_imports_nothing_from_before_the_fresh_start() -> None:
    raids = _Raids()
    result = sync.sync_guild_reports(_settings(sync_since=FRESH_START), raids=raids, budget=_NoBudget())
    assert result["imported"] == ["NEW"] and raids.analysed == ["NEW"]


def test_a_blank_fresh_start_date_means_none() -> None:
    assert _settings(sync_since="").sync_since is None
    assert _settings(sync_since=" ").sync_since is None
    assert _settings(sync_since="2026-12-09").sync_since == FRESH_START
