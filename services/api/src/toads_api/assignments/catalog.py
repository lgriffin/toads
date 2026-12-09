"""The groups an assignment sheet holds, in the order the sheet shows them, and the raid markers a row may carry. The
web app keeps the same lists in `apps/web/src/lib/assignments.ts`; `test_assignments.py` keeps the two in step. Ids are
stored, so never rename one; a new group needs no migration."""

from __future__ import annotations

from dataclasses import dataclass

# A sheet's sections, top to bottom.
SECTIONS: dict[str, str] = {
    "raid": "Raid-wide assignments",
    "tanks": "Tanks and tank healing",
    "trash": "Trash assignments",
}

# The in-game raid target markers, in the game's own order (1 is the star, 8 the skull).
MARKERS: dict[str, str] = {
    "star": "Star",
    "circle": "Circle",
    "diamond": "Diamond",
    "triangle": "Triangle",
    "moon": "Moon",
    "square": "Square",
    "cross": "Cross",
    "skull": "Skull",
}

# Who can interrupt in TBC: Kick, Pummel or Shield Bash, Earth Shock, Counterspell.
_KICKERS = ("rogue", "warrior", "shaman", "mage")
# Who can crowd control: Polymorph, Shackle Undead, Banish or Fear, Sap, Freezing Trap, Hibernate.
_CC = ("mage", "priest", "warlock", "rogue", "hunter", "druid")


@dataclass(frozen=True)
class GroupSpec:
    id: str
    section: str
    name: str
    # The heading over a row's person, and over what they are given (None when a row is only a person).
    who: str
    to: str | None
    # A row may carry a raid marker.
    marker: bool = False
    # Who "Fill from roster" offers for the group: these classes, or these roles.
    classes: tuple[str, ...] = ()
    roles: tuple[str, ...] = ()


GROUPS: dict[str, GroupSpec] = {
    g.id: g
    for g in [
        GroupSpec("judgements", "raid", "Judgements", "Paladin", "Judgement", classes=("paladin",)),
        GroupSpec("curses", "raid", "Curses", "Warlock", "Curse", classes=("warlock",)),
        GroupSpec("soulstones", "raid", "Soulstones", "Warlock", "On", classes=("warlock",)),
        GroupSpec("misdirects", "raid", "Misdirect rotation", "Hunter", "On", classes=("hunter",)),
        GroupSpec("kicks", "raid", "Kicks", "Kicker", "Target", marker=True, classes=_KICKERS),
        GroupSpec("backup_kicks", "raid", "Backup kicks", "Kicker", "Target", marker=True, classes=_KICKERS),
        GroupSpec("innervates", "raid", "Innervates", "Druid", "On", classes=("druid",)),
        GroupSpec("tanks", "tanks", "Tank assignments", "Tank", "Target", marker=True, roles=("tank",)),
        GroupSpec("tank_healing", "tanks", "Tank healing", "Healer", "Tank", marker=True, roles=("healer",)),
        GroupSpec("trash_healing", "trash", "Trash healing", "Healer", "Tank", marker=True, roles=("healer",)),
        GroupSpec("crowd_control", "trash", "Crowd control", "Who", "How", marker=True, classes=_CC),
    ]
}
