"""A fresh start for the logs (REQ-DEV-OPS-007, ADMIN_GUIDE.md "Fresh start for the logs").

`toads-worker flush-logs` deletes the guild's raids from before TOADS_SYNC_SINCE, with everything the analyzer stored
for them (fights, per-player rows, uptimes), and the pages the hub built from them (Logs, the analyzer widgets, Me's
performance, badges and "Your raids", the reference lists and the comparisons of those raids). The worker's publish
jobs rebuild those pages from the raids that are left on their next turn.

It never touches members, accounts, Discord identity, claims, named characters, role badges, awards, officer grants,
assignments, strategy docs, loot priority, recruitment, bank data, raid sheets, or other guilds' (reference) raids. A
character someone has claimed or named as their main stays in wcl-store even with no raids left, so the claim still
points at it and their next logged raid lands on it; any other character left with no raids goes.

Every step runs in one transaction. Without `--confirm` it is a dry run: the same deletes run and are rolled back, so
the counts it prints are exactly what a confirmed run removes. TOADS_SYNC_SINCE must be set first, so the next sync
does not import the deleted raids straight back (jobs/sync.py). `scripts/flush-logs.sh` takes a backup, stops the
scheduler, runs this and starts the scheduler again.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date
from typing import Any, cast

from hub_db import (
    AnalyzerBadgePage,
    AnalyzerCharacterBuild,
    AnalyzerCharacterPage,
    AnalyzerHomePage,
    AnalyzerPerformancePage,
    CharacterClaim,
    LogIndex,
    LogRaid,
    MainSwapRequest,
    Member,
    NightHomePage,
    ReferenceComparison,
    ReferenceNight,
    ReferencePage,
)
from sqlalchemy import Connection, Engine, Table, delete, func, inspect, select, union
from wcl_store.postgres import schema as t

from toads_worker import store
from toads_worker.settings import Settings

# Pages the worker rebuilds in full on its next turn: emptied, not filtered.
REBUILT_PAGES = (
    LogIndex,
    AnalyzerHomePage,
    NightHomePage,
    AnalyzerPerformancePage,
    AnalyzerBadgePage,
    AnalyzerCharacterPage,
    AnalyzerCharacterBuild,
    ReferencePage,
)


class FlushRefusedError(RuntimeError):
    """The flush would not leave a fresh start: nothing was deleted."""


def _references(table: Table, target: str) -> bool:
    return any(fk.column.table.name == target for fk in table.foreign_keys)


def _count(conn: Connection, table: Table) -> int:
    return int(conn.execute(select(func.count()).select_from(table)).scalar_one())


def _tables(conn: Connection) -> list[Table]:
    """wcl-store's tables and the hub's rebuilt pages that exist in this database, for the before/after counts."""
    hub: list[Table] = [
        cast(Table, model.__table__) for model in (*REBUILT_PAGES, LogRaid, ReferenceComparison, ReferenceNight)
    ]
    present = set(inspect(conn).get_table_names())
    return [table for table in (*t.metadata.sorted_tables, *hub) if table.name in present]


def _delete_raids(conn: Connection, since: date) -> list[str]:
    """Delete the guild's raids from before `since` and every row stored for them; returns their report codes."""
    old = (t.raids.c.source == "guild") & (t.raids.c.raid_date < since.isoformat())
    codes: list[str] = list(conn.scalars(select(t.raids.c.report_id).where(old)))
    doomed = select(t.raids.c.id).where(old)
    # Children first; their own children (spells, abilities, encounter rows) go by ON DELETE CASCADE.
    for table in reversed(t.metadata.sorted_tables):
        if table is not t.raids and _references(table, "raids"):
            conn.execute(delete(table).where(table.c.raid_id.in_(doomed)))
    conn.execute(delete(t.raids).where(old))
    return codes


def _delete_unheld_characters(conn: Connection) -> None:
    """Characters no stored raid mentions any more and no member holds, claims or named as main."""
    used = [select(table.c.character_id) for table in t.metadata.sorted_tables if _references(table, "characters")]
    held = [
        select(CharacterClaim.character_id),
        select(MainSwapRequest.character_id),
        select(Member.main_character_id).where(Member.main_character_id.is_not(None)),
        select(Member.name_character_id).where(Member.name_character_id.is_not(None)),
    ]
    keep = union(*used, *held).subquery()
    conn.execute(delete(t.characters).where(t.characters.c.id.not_in(select(keep.c[0]))))


def _delete_pages(conn: Connection, codes: list[str]) -> None:
    for model in REBUILT_PAGES:
        conn.execute(delete(model))
    conn.execute(delete(LogRaid).where(LogRaid.report_id.in_(codes)))
    conn.execute(delete(ReferenceComparison).where(ReferenceComparison.guild_report.in_(codes)))
    # A comparison's night is keyed "<guild report>/<reference report>", and report codes are 16 characters; a
    # reference's own key has no slash.
    prefixes = [f"{code}/" for code in codes]
    conn.execute(delete(ReferenceNight).where(func.substr(ReferenceNight.key, 1, 17).in_(prefixes)))


def flush_logs(engine: Engine, since: date | None, *, confirm: bool) -> dict[str, Any]:
    """Delete the guild's raids from before `since` and the hub pages built from them; a dry run unless `confirm`.

    Returns the rows each table loses (only tables that lose some), how many guild raids go and stay, and whether it
    was a dry run.
    """
    if since is None:
        raise FlushRefusedError(
            "Set TOADS_SYNC_SINCE (YYYY-MM-DD, the first raid to keep) in services/worker/.env first: "
            "without it the next sync imports the deleted raids again"
        )
    with engine.connect() as conn, conn.begin() as transaction:
        tables = _tables(conn)
        before = {table.name: _count(conn, table) for table in tables}
        codes = _delete_raids(conn, since)
        _delete_unheld_characters(conn)
        _delete_pages(conn, codes)
        after = {table.name: _count(conn, table) for table in tables}
        kept_raids = select(func.count()).select_from(t.raids).where(t.raids.c.source == "guild")
        kept = int(conn.execute(kept_raids).scalar_one())
        if confirm:
            transaction.commit()
        else:
            transaction.rollback()
    removed = {name: before[name] - after[name] for name in before if before[name] != after[name]}
    return {
        "dry_run": not confirm,
        "since": since.isoformat(),
        "guild_raids_removed": len(codes),
        "guild_raids_kept": kept,
        "rows_removed": removed,
    }


def cli(settings: Settings, args: list[str], say: Callable[[str], None]) -> int:
    """`toads-worker flush-logs [--confirm]`: prints what goes as JSON; returns the exit status."""
    if args not in ([], ["--confirm"]):
        say("usage: toads-worker flush-logs [--confirm]")
        return 64
    engine = store.engine_for(settings.database_url.get_secret_value())
    try:
        result = flush_logs(engine, settings.sync_since, confirm=bool(args))
    except FlushRefusedError as exc:
        say(f"flush-logs: {exc}")
        return 78
    say(json.dumps(result, indent=2))
    if result["dry_run"]:
        say("flush-logs: dry run, nothing was deleted; run it again with --confirm to delete these")
    return 0
