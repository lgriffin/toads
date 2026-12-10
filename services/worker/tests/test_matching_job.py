"""The worker asks the hub to match characters members named by hand (REQ-HUB-ME-009)."""

from __future__ import annotations

import httpx
import pytest
from pydantic import SecretStr
from toads_worker.jobs import matching
from toads_worker.settings import Settings


def _settings(token: str = "test-service-token") -> Settings:  # noqa: S107 - a test token
    return Settings(
        database_url=SecretStr("postgresql+psycopg://u:p@localhost/db"),
        redis_url="redis://localhost",
        wcl_client_id="id",
        wcl_client_secret=SecretStr("replace-me"),
        wcl_guild_id=1,
        credentials_keys=SecretStr("replace-me"),
        hub_service_token=SecretStr(token),
    )


def test_match_posts_to_the_hub_with_the_service_token() -> None:
    seen: list[tuple[str, str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, request.headers["authorization"]))
        return httpx.Response(200, json={"claimed": 2, "waiting": 1})

    hub = httpx.Client(base_url="http://hub.test", transport=httpx.MockTransport(handler))
    assert matching.match_characters(_settings(), hub=hub) == {"claimed": 2, "waiting": 1}
    assert seen == [("POST", "/api/worker/declared-characters/match", "Bearer test-service-token")]


def test_a_refusal_names_the_hubs_reason() -> None:
    hub = httpx.Client(base_url="http://hub.test", transport=httpx.MockTransport(lambda _r: httpx.Response(401)))
    with pytest.raises(httpx.HTTPStatusError, match="The hub said"):
        matching.match_characters(_settings(), hub=hub)


def test_match_needs_a_service_token() -> None:
    with pytest.raises(RuntimeError, match="HUB_SERVICE_TOKEN"):
        matching.match_characters(_settings(token=""))
