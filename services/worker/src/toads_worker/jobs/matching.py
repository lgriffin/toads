"""Characters members named by hand, matched to the guild's logs (REQ-HUB-ME-009, docs/setup.md).

Members name the characters the logs have not seen yet on /setup. The hub API holds the matching rules (case- and
accent-tolerant, the claim rules, the officers' notice), so this job only asks it to run them over every member once
the sync has imported new raids: a named character turns into a claim on its first logged raid, without its owner
having to come back to /setup.
"""

from __future__ import annotations

from typing import Any

import httpx

from toads_worker import hub_api
from toads_worker.settings import Settings

PATH = "/api/worker/declared-characters/match"


def match_characters(settings: Settings, hub: httpx.Client | None = None) -> dict[str, Any]:
    """Ask the hub to claim every named character the logs now know; returns its count of claimed and waiting."""
    with hub_api.client(settings, hub) as client:
        return hub_api.post(settings, PATH, client)
