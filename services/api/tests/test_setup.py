"""The first sign-in setup: sign-in lands on it until it is done, the first main, and named characters the logs have not
seen yet (REQ-HUB-ME-007, docs/setup.md)."""

from __future__ import annotations

from hub_db import AuditEntry, DeclaredCharacter, Member
from sqlalchemy import select, update
from toads_api.notify import OFFICERS_OUTBOX
from toads_api.testing.fake_discord import FakeUser

from conftest import HUB, Hub


def _land(hub: Hub, user: FakeUser) -> str:
    r = hub.callback(hub.authorize(hub.start_login(), user))
    assert r.status_code == 303
    hub.client.cookies.clear()
    return str(r.headers["location"])


def test_a_raider_lands_on_setup_until_they_finish_it(hub: Hub) -> None:
    user = hub.user(("wed", "raider"), nick="Hopscotch")
    assert _land(hub, user) == f"{HUB}/setup"
    sid = hub.login(user)
    assert hub.get("/api/session", sid).json()["needs_setup"] is True
    assert hub.get("/api/me/setup", sid).json() == {"done": False, "main": None, "declared": [], "main_open": True}

    assert hub.post("/api/me/setup/done", sid).json() == {"done": True}
    assert hub.get("/api/session", sid).json()["needs_setup"] is False
    assert hub.get("/api/me/setup", sid).json()["done"] is True
    assert _land(hub, user) == f"{HUB}/hub"


def test_members_without_a_raid_role_and_recruits_skip_setup(hub: Hub) -> None:
    guest = hub.user(nick="Newt")
    assert _land(hub, guest) == f"{HUB}/hub"
    assert hub.get("/api/session", hub.login(guest)).json()["needs_setup"] is False
    # Not sent there, but welcome: every member may add their characters.
    assert hub.get("/api/me/setup", hub.login(guest)).status_code == 200
    raider = hub.user(("wed", "raider"))
    login = hub.client.get("/auth/login?next=recruit", follow_redirects=False)
    assert hub.callback(hub.authorize(login, raider)).headers["location"] == f"{HUB}/recruit"


def test_the_main_claimed_first_stays_main_after_an_alt_is_approved(hub: Hub) -> None:
    sid = hub.login(hub.user(("wed", "raider"), nick="Ribbit"))
    croak = hub.post("/api/claims", sid, {"character_id": 3}).json()
    assert croak["status"] == "pending"
    assert hub.post("/api/me/setup/main", sid, {"character_id": 3}).status_code == 204
    assert hub.get("/api/me/setup", sid).json()["main"] == {"name": "Croak", "status": "pending"}
    # Ribbit matches the nickname, so it is approved at once; Croak stays the named main once an officer approves it.
    assert hub.post("/api/claims", sid, {"character_id": 2}).json()["status"] == "approved"
    wed = hub.login(hub.user(("wed", "officer")))
    hub.post(f"/api/days/wed/claims/{croak['id']}/approve", wed)
    assert hub.get("/api/me/main", sid).json()["main"] == {"character_id": 3, "character_name": "Croak"}
    assert hub.get("/api/me/setup", sid).json()["main"] == {"name": "Croak", "status": "approved"}
    # Holding approved characters, the main changes only by a main swap.
    assert hub.get("/api/me/setup", sid).json()["main_open"] is False
    assert hub.post("/api/me/setup/main", sid, {"character_id": 2}).status_code == 409


def test_the_first_main_must_be_a_live_claim_of_theirs(hub: Hub) -> None:
    sid = hub.login(hub.user(("wed", "raider")))
    assert hub.post("/api/me/setup/main", sid, {"character_id": 3}).status_code == 404
    other = hub.login(hub.user(("wed", "raider")))
    hub.post("/api/claims", other, {"character_id": 3})
    assert hub.post("/api/me/setup/main", sid, {"character_id": 3}).status_code == 404


def test_a_character_the_logs_know_is_claimed_at_once(hub: Hub) -> None:
    sid = hub.login(hub.user(("wed", "raider")))
    r = hub.post("/api/me/setup/characters", sid, {"name": "  croak ", "wow_class": "mage", "main": True})
    assert r.status_code == 201
    out = r.json()
    assert out["declared"] is None
    assert (out["claim"]["character_name"], out["claim"]["status"]) == ("Croak", "pending")
    with hub.db() as db:
        assert [a.action for a in db.scalars(select(AuditEntry))] == ["setup.main"]


def test_a_new_alt_waits_by_name_and_class_until_the_logs_see_it(hub: Hub) -> None:
    sid = hub.login(hub.user(("wed", "raider")))
    r = hub.post("/api/me/setup/characters", sid, {"name": "Tadpole", "wow_class": "druid", "main": True})
    assert r.status_code == 201
    named = r.json()["declared"]
    assert (named["name"], named["wow_class"], named["main"]) == ("Tadpole", "druid", True)
    assert hub.post("/api/me/setup/characters", sid, {"name": "tadpole", "wow_class": "druid"}).status_code == 409
    alt = hub.post("/api/me/setup/characters", sid, {"name": "Lily  Pad", "wow_class": "priest"}).json()["declared"]
    assert alt["name"] == "Lily Pad"
    state = hub.get("/api/me/setup", sid).json()
    assert [d["name"] for d in state["declared"]] == ["Tadpole", "Lily Pad"]
    assert state["main"] == {"name": "Tadpole", "status": "not_in_logs"}

    # The worker sees Tadpole in a log: the next visit claims it and makes it the main once approved.
    hub.characters.names[9] = "Tadpole"
    state = hub.get("/api/me/setup", sid).json()
    assert [d["name"] for d in state["declared"]] == ["Lily Pad"]
    (claim,) = hub.get("/api/claims", sid).json()
    assert (claim["character_name"], claim["status"]) == ("Tadpole", "pending")
    wed = hub.login(hub.user(("wed", "officer")))
    hub.post(f"/api/days/wed/claims/{claim['id']}/approve", wed)
    assert hub.get("/api/me/main", sid).json()["main"]["character_name"] == "Tadpole"

    assert hub.delete(f"/api/me/setup/characters/{alt['id']}", sid).status_code == 204
    assert hub.get("/api/me/setup", sid).json()["declared"] == []


def test_a_named_character_someone_else_holds_stays_named(hub: Hub) -> None:
    holder = hub.login(hub.user(("wed", "raider")))
    sid = hub.login(hub.user(("wed", "raider")))
    hub.post("/api/me/setup/characters", sid, {"name": "Toadstool", "wow_class": "rogue"})
    hub.characters.names[10] = "Toadstool"
    hub.post("/api/claims", holder, {"character_id": 10})
    assert [d["name"] for d in hub.get("/api/me/setup", sid).json()["declared"]] == ["Toadstool"]


def test_named_characters_are_the_members_own(hub: Hub) -> None:
    sid = hub.login(hub.user(("wed", "raider")))
    other = hub.login(hub.user(("wed", "raider")))
    row = hub.post("/api/me/setup/characters", sid, {"name": "Tadpole", "wow_class": "druid"}).json()["declared"]
    assert hub.delete(f"/api/me/setup/characters/{row['id']}", other).status_code == 404
    assert hub.post("/api/me/setup/characters", sid, {"name": "Newt", "wow_class": "bard"}).status_code == 422
    with hub.db() as db:
        assert db.scalars(select(DeclaredCharacter.name)).all() == ["Tadpole"]


def test_a_named_main_is_refused_once_they_hold_an_approved_character(hub: Hub) -> None:
    sid = hub.login(hub.user(("wed", "raider"), nick="Hopscotch"))
    hub.post("/api/claims", sid, {"character_id": 1})
    r = hub.post("/api/me/setup/characters", sid, {"name": "Tadpole", "wow_class": "druid", "main": True})
    assert r.status_code == 409
    assert hub.post("/api/me/setup/characters", sid, {"name": "Tadpole", "wow_class": "druid"}).status_code == 201


def test_a_named_main_replaces_a_pending_one_and_an_alt_never_stands_in(hub: Hub) -> None:
    sid = hub.login(hub.user(("wed", "raider"), nick="Ribbit"))
    hub.post("/api/claims", sid, {"character_id": 3})
    hub.post("/api/me/setup/main", sid, {"character_id": 3})
    # Ribbit matches the nickname and is approved at once, but Croak stays the main they named.
    hub.post("/api/claims", sid, {"character_id": 2})
    state = hub.get("/api/me/setup", sid).json()
    assert (state["main"], state["main_open"]) == ({"name": "Croak", "status": "pending"}, True)
    # Changing their mind to a character the logs have not seen moves the main to it.
    hub.post("/api/me/setup/characters", sid, {"name": "Tadpole", "wow_class": "druid", "main": True})
    assert hub.get("/api/me/setup", sid).json()["main"] == {"name": "Tadpole", "status": "not_in_logs"}
    # And back to a held character: the named row is no longer the main.
    assert hub.post("/api/me/setup/main", sid, {"character_id": 3}).status_code == 204
    state = hub.get("/api/me/setup", sid).json()
    assert state["main"] == {"name": "Croak", "status": "pending"}
    assert [d["main"] for d in state["declared"]] == [False]


def test_a_named_main_that_raids_becomes_main_even_after_a_nickname_alt(hub: Hub) -> None:
    sid = hub.login(hub.user(("wed", "raider"), nick="Ribbit"))
    hub.post("/api/me/setup/characters", sid, {"name": "Tadpole", "wow_class": "druid", "main": True})
    hub.post("/api/claims", sid, {"character_id": 2})
    assert hub.get("/api/me/setup", sid).json()["main"] == {"name": "Tadpole", "status": "not_in_logs"}
    hub.characters.names[9] = "Tadpole"
    assert hub.get("/api/me/setup", sid).json()["main"] == {"name": "Tadpole", "status": "pending"}


def test_a_named_character_already_theirs_or_turned_down_clears_without_a_new_claim(hub: Hub) -> None:
    sid = hub.login(hub.user(("wed", "raider")))
    wed = hub.login(hub.user(("wed", "officer")))
    hub.post("/api/me/setup/characters", sid, {"name": "Tadpole", "wow_class": "druid"})
    hub.post("/api/me/setup/characters", sid, {"name": "Newt", "wow_class": "mage"})
    hub.characters.names.update({9: "Tadpole", 10: "Newt"})
    tadpole = hub.post("/api/claims", sid, {"character_id": 9}).json()
    newt = hub.post("/api/claims", sid, {"character_id": 10}).json()
    hub.post(f"/api/days/wed/claims/{newt['id']}/reject", wed, {"reason": "Not yours"})
    state = hub.get("/api/me/setup", sid).json()
    assert state["declared"] == []
    claims = {c["character_name"]: c for c in hub.get("/api/claims", sid).json()}
    assert (claims["Tadpole"]["id"], claims["Newt"]["status"]) == (tadpole["id"], "rejected")


def test_naming_a_logged_main_clears_an_earlier_named_one(hub: Hub) -> None:
    sid = hub.login(hub.user(("wed", "raider")))
    hub.post("/api/me/setup/characters", sid, {"name": "Tadpole", "wow_class": "druid", "main": True})
    hub.post("/api/me/setup/characters", sid, {"name": "Croak", "wow_class": "mage", "main": True})
    state = hub.get("/api/me/setup", sid).json()
    assert state["main"] == {"name": "Croak", "status": "pending"}
    assert [(d["name"], d["main"]) for d in state["declared"]] == [("Tadpole", False)]


def test_an_officer_granted_or_super_admin_member_meets_setup_at_sign_in(hub: Hub) -> None:
    officer = hub.user(("wed", "officer"))
    assert _land(hub, officer) == f"{HUB}/setup"


# ---------------------------------------------------------------- REQ-HUB-ME-009: matched after each sync

WORKER = {"Authorization": "Bearer test-service-token"}
MATCH = "/api/worker/declared-characters/match"


def test_matching_needs_the_service_token(hub: Hub) -> None:
    assert hub.client.post(MATCH).status_code == 401
    assert hub.client.post(MATCH, headers={"Authorization": "Bearer nope"}).status_code == 401


def test_a_name_matching_the_nickname_is_approved_and_nights_follow_the_member(hub: Hub) -> None:
    sid = hub.login(hub.user(("sun", "raider"), nick="Big Toad"))
    hub.post("/api/me/setup/characters", sid, {"name": "big  toad", "wow_class": "warrior", "main": True})
    hub.characters.names[12] = "Big Toad"
    assert hub.client.post(MATCH, headers=WORKER).json() == {"claimed": 1, "waiting": 0}
    (claim,) = hub.get("/api/claims", sid).json()
    assert (claim["character_name"], claim["status"], claim["raid_day_id"]) == ("Big Toad", "approved", "sun")
    assert hub.get("/api/me/setup", sid).json()["main"] == {"name": "Big Toad", "status": "approved"}


def test_the_exact_spelling_wins_when_accents_tell_two_apart(hub: Hub) -> None:
    sid = hub.login(hub.user(("wed", "raider")))
    r = hub.post("/api/me/setup/characters", sid, {"name": "HÖPSCOTCH-Spineshatter", "wow_class": "rogue"})
    assert r.json()["claim"]["character_name"] == "Höpscotch"
    assert (
        hub.post("/api/me/setup/characters", sid, {"name": "croák", "wow_class": "mage"}).json()["claim"][
            "character_name"
        ]
        == "Croak"
    )


def test_the_same_name_with_a_realm_is_already_named_but_accents_count(hub: Hub) -> None:
    sid = hub.login(hub.user(("wed", "raider")))
    assert hub.post("/api/me/setup/characters", sid, {"name": "Tadpole", "wow_class": "druid"}).status_code == 201
    r = hub.post("/api/me/setup/characters", sid, {"name": "TADPOLE-Spineshatter", "wow_class": "druid"})
    assert r.status_code == 409
    # Accents can tell two characters apart, so the accented spelling is a name of its own.
    assert hub.post("/api/me/setup/characters", sid, {"name": "Tádpole", "wow_class": "druid"}).status_code == 201


def test_members_with_no_raid_night_now_wait_for_their_own_visit(hub: Hub) -> None:
    sid = hub.login(hub.user(("wed", "raider"), nick="Newt"))
    hub.post("/api/me/setup/characters", sid, {"name": "Newt", "wow_class": "mage"})
    with hub.db() as db, db.begin():
        db.execute(update(Member).values(raid_days=[]))
    hub.characters.names[13] = "Newt"
    assert hub.client.post(MATCH, headers=WORKER).json() == {"claimed": 0, "waiting": 1}
    assert hub.get("/api/claims", sid).json() == []


def _named(hub: Hub, sid: str, name: str) -> int:
    row: int = hub.post("/api/me/setup/characters", sid, {"name": name, "wow_class": "rogue"}).json()["declared"]["id"]
    return row


def test_match_says_when_a_name_could_be_two_characters_or_someone_else_holds_it(hub: Hub) -> None:
    sid = hub.login(hub.user(("wed", "raider")))
    hub.characters.names.pop(1)
    hub.characters.names.pop(4)
    either = _named(hub, sid, "Hopscótch")
    taken = _named(hub, sid, "Toadstool")
    hub.characters.names.update({1: "Hopscotch", 4: "Höpscotch", 10: "Toadstool"})
    holder = hub.login(hub.user(("wed", "raider")))
    hub.post("/api/claims", holder, {"character_id": 10})
    assert hub.post(f"/api/me/setup/characters/{either}/match", sid).json()["result"] == "ambiguous"
    assert hub.post(f"/api/me/setup/characters/{taken}/match", sid).json()["result"] == "held"


def test_match_acts_on_the_members_own_named_characters_only(hub: Hub) -> None:
    sid = hub.login(hub.user(("wed", "raider")))
    other = hub.login(hub.user(("wed", "raider")))
    row = _named(hub, sid, "Tadpole")
    assert hub.post(f"/api/me/setup/characters/{row}/match", other).status_code == 404
    assert hub.post("/api/me/setup/characters/999/match", sid).status_code == 404
    assert hub.post(f"/api/me/setup/characters/{row}/match", None).status_code == 401


def test_a_matched_main_is_claimed_and_named_main(hub: Hub) -> None:
    sid = hub.login(hub.user(("wed", "raider"), nick="Tadpole"))
    row = hub.post("/api/me/setup/characters", sid, {"name": "Tadpole", "wow_class": "druid", "main": True}).json()
    hub.characters.names[9] = "Tadpole"
    answer = hub.post(f"/api/me/setup/characters/{row['declared']['id']}/match", sid).json()
    assert (answer["result"], answer["claim"]["status"]) == ("claimed", "approved")
    assert hub.get("/api/me/setup", sid).json()["main"] == {"name": "Tadpole", "status": "approved"}


def test_match_reports_a_claim_the_member_already_has_without_asking_officers_again(hub: Hub) -> None:
    sid = hub.login(hub.user(("wed", "raider")))
    row = _named(hub, sid, "Tadpole")
    hub.characters.names[9] = "Tadpole"
    claim = hub.post("/api/claims", sid, {"character_id": 9}).json()
    admin = hub.login(hub.user(("global", "officer")))
    hub.post(f"/api/days/wed/claims/{claim['id']}/reject", admin, {"reason": "not yours"})

    def count() -> int:
        n: int = hub.client.portal.call(hub.redis.llen, OFFICERS_OUTBOX)
        return n

    before = count()
    answer = hub.post(f"/api/me/setup/characters/{row}/match", sid).json()
    assert (answer["result"], answer["claim"]["status"]) == ("claimed", "rejected")
    assert count() == before
