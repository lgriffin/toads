"""Find a crafter (docs/crafters.md): the rules in CraftService and the routes."""

from __future__ import annotations

import httpx
import pytest
from toads_api.crafts.repository import InMemoryCraftRepository
from toads_api.crafts.service import MAX_CRAFTS, NOTE_MAX, CraftError, CraftService
from toads_api.loot.catalogue import CatalogueItem, ItemCatalogue
from toads_api.professions.repository import InMemoryProfessionRepository, ProfessionRecord

from conftest import Hub

NAMES = {1: "Hopscotch", 2: "Lilypadd", 3: "Ribbit"}
TITANS, SUPREME, REAPER, LIONHEART = 13510, 13512, 12784, 12640
CATALOGUE = ItemCatalogue(
    [
        CatalogueItem(TITANS, "Flask of the Titans", 1, 60, "INVTYPE_NON_EQUIP_IGNORE"),
        CatalogueItem(SUPREME, "Flask of Supreme Power", 1, 60, "INVTYPE_NON_EQUIP_IGNORE"),
        CatalogueItem(REAPER, "Arcanite Reaper", 3, 63, "INVTYPE_2HWEAPON"),
        CatalogueItem(LIONHEART, "Lionheart Helm", 4, 61, "INVTYPE_HEAD"),
    ]
    + [CatalogueItem(100 + i, f"Filler {i}", 1, 1, "") for i in range(MAX_CRAFTS + 1)]
)


def _service(
    repo: InMemoryCraftRepository | None = None, professions: InMemoryProfessionRepository | None = None
) -> CraftService:
    return CraftService(
        repo or InMemoryCraftRepository(),
        professions or InMemoryProfessionRepository(),
        lambda: CATALOGUE,
        lambda ids: {i: NAMES[i] for i in ids if i in NAMES},
    )


# ---------------------------------------------------------------- rules


def test_a_member_lists_catalogue_items_with_a_crafting_profession_and_a_note() -> None:
    svc = _service()
    added = svc.add(1, TITANS, "alchemy", "  Bring   the mats ")
    assert (added.item.item_name, added.profession, added.note) == ("Flask of the Titans", "alchemy", "Bring the mats")
    svc.add(1, REAPER, None, None)
    # Listing an item again changes it rather than adding a second row, and keeps when it was first listed.
    again = svc.add(1, TITANS, "alchemy", "")
    assert again.note is None and again.added_at == added.added_at
    assert [c.item.item_name for c in svc.mine(1)] == ["Arcanite Reaper", "Flask of the Titans"]
    for item_id, profession, note, code in (
        (999_999, None, None, 404),
        (TITANS, "archaeology", None, 422),
        (TITANS, "herbalism", None, 422),
        (TITANS, None, "x" * (NOTE_MAX + 1), 422),
    ):
        with pytest.raises(CraftError) as info:
            svc.add(1, item_id, profession, note)
        assert info.value.status == code
    svc.remove(1, REAPER)
    with pytest.raises(CraftError) as gone:
        svc.remove(1, REAPER)
    assert gone.value.status == 404
    assert [c.item.item_id for c in svc.mine(1)] == [TITANS]


def test_a_member_lists_at_most_max_crafts_items() -> None:
    svc = _service()
    for i in range(MAX_CRAFTS):
        svc.add(1, 100 + i, None, None)
    with pytest.raises(CraftError):
        svc.add(1, 100 + MAX_CRAFTS, None, None)
    # Changing one already listed still works at the cap.
    assert svc.add(1, 100, "cooking", "Fish feasts").note == "Fish feasts"


def test_find_matches_every_word_and_puts_the_guilds_crafters_and_top_skill_first() -> None:
    professions = InMemoryProfessionRepository()
    professions.rows = {
        1: [ProfessionRecord(1, "alchemy", 280)],
        2: [ProfessionRecord(2, "alchemy", 300)],
        3: [ProfessionRecord(3, "alchemy", 250)],
    }
    professions.designate("alchemy", 3, None, by=1, raid_day=None)
    svc = _service(professions=professions)
    svc.add(1, TITANS, "alchemy", None)
    svc.add(2, TITANS, "alchemy", "Have the recipe")
    svc.add(3, TITANS, "alchemy", None)
    svc.add(2, SUPREME, "alchemy", None)
    svc.add(1, LIONHEART, "blacksmithing", None)

    found = svc.find("titans flask")
    assert [f.item.item_name for f in found] == ["Flask of the Titans"]
    crafters = found[0].crafters
    assert [(c.member_name, c.skill, c.guild_crafter) for c in crafters] == [
        ("Ribbit", 250, True),
        ("Lilypadd", 300, False),
        ("Hopscotch", 280, False),
    ]
    assert crafters[1].note == "Have the recipe"
    # A profession they do not list on Me shows no skill.
    assert svc.find("lionheart")[0].crafters[0].skill is None
    # An empty search lists everything, best quality first; a profession narrows it.
    assert [f.item.item_name for f in svc.find("")] == [
        "Lionheart Helm",
        "Flask of Supreme Power",
        "Flask of the Titans",
    ]
    assert [f.item.item_name for f in svc.find("", "blacksmithing")] == ["Lionheart Helm"]
    assert svc.find("reaper") == []
    with pytest.raises(CraftError):
        svc.find("f")


def test_find_leaves_out_members_who_left_the_guild() -> None:
    repo = InMemoryCraftRepository()
    svc = _service(repo)
    svc.add(1, REAPER, "blacksmithing", None)
    svc.add(9, REAPER, "blacksmithing", None)
    svc.add(9, LIONHEART, "blacksmithing", None)
    found = svc.find("")
    assert [(f.item.item_name, [c.member_name for c in f.crafters]) for f in found] == [
        ("Arcanite Reaper", ["Hopscotch"])
    ]


def test_an_item_the_catalogue_drops_keeps_its_listed_name() -> None:
    repo = InMemoryCraftRepository()
    svc = _service(repo)
    svc.add(1, TITANS, None, None)
    svc._catalogue = lambda: ItemCatalogue([])
    mine = svc.mine(1)
    assert (mine[0].item.item_name, mine[0].item.quality) == ("Flask of the Titans", -1)
    # It can still be changed, but not newly listed by anyone else.
    assert svc.add(1, TITANS, "alchemy", "Still have it").note == "Still have it"
    with pytest.raises(CraftError):
        svc.add(2, TITANS, None, None)
    assert [f.item.item_name for f in svc.find("titans")] == ["Flask of the Titans"]


def test_search_matches_the_catalogues_current_name() -> None:
    svc = _service()
    svc.add(1, TITANS, None, None)
    svc._catalogue = lambda: ItemCatalogue([CatalogueItem(TITANS, "Flask of the Titan Lords", 1, 60, "")])
    assert [f.item.item_name for f in svc.find("lords")] == ["Flask of the Titan Lords"]


def test_a_note_with_a_null_character_is_refused() -> None:
    with pytest.raises(CraftError) as info:
        _service().add(1, TITANS, None, "bad\x00note")
    assert info.value.status == 422


# ---------------------------------------------------------------- routes


def _put(hub: Hub, path: str, sid: str | None, body: object) -> httpx.Response:
    return hub.client.put(path, headers=hub.as_(sid), json=body)


def test_members_list_crafts_and_any_member_finds_them(hub: Hub) -> None:
    lily = hub.login(hub.user(("wed", "raider"), nick="Lilypadd"))
    social = hub.login(hub.user(nick="Puddle"))
    assert hub.get("/api/me/crafts", lily).json() == []

    picked = hub.get("/api/crafts/items?q=flask of the titans", lily)
    assert picked.status_code == 200, picked.text
    assert picked.json()[0]["id"] == TITANS
    assert hub.get("/api/crafts/items?q=f", lily).status_code == 422

    _put(hub, "/api/me/professions", lily, {"professions": [{"profession": "alchemy", "skill": 300}]})
    r = _put(hub, f"/api/me/crafts/{TITANS}", lily, {"profession": "alchemy", "note": "Bring the mats"})
    assert r.status_code == 200, r.text
    assert r.json()["item"]["name"] == "Flask of the Titans"
    assert _put(hub, "/api/me/crafts/999999999", lily, {}).status_code == 404
    assert _put(hub, f"/api/me/crafts/{TITANS}", lily, {"profession": "skinning"}).status_code == 422

    # A member on no raid night searches too.
    found = hub.get("/api/crafters?q=titans", social)
    assert found.status_code == 200, found.text
    assert found.json() == [
        {
            "item": {"id": TITANS, "name": "Flask of the Titans", "quality": 1, "item_level": 60},
            "crafters": [
                {
                    "member_id": found.json()[0]["crafters"][0]["member_id"],
                    "member_name": "Lilypadd",
                    "profession": "alchemy",
                    "skill": 300,
                    "specialisation": None,
                    "note": "Bring the mats",
                    "guild_crafter": False,
                }
            ],
        }
    ]
    assert hub.get("/api/crafters?profession=blacksmithing", social).json() == []
    assert hub.get("/api/crafters?q=x", social).status_code == 422
    assert hub.get("/api/crafters", None).status_code == 401

    assert hub.client.delete(f"/api/me/crafts/{TITANS}", headers=hub.as_(lily)).status_code == 204
    assert hub.client.delete(f"/api/me/crafts/{TITANS}", headers=hub.as_(lily)).status_code == 404
    assert hub.get("/api/crafters", social).json() == []
