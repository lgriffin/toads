# Raid assignments

Each raid night's officers keep **assignment sheets**: who judges, curses, soulstones, misdirects, kicks, backs up the
kicks and innervates; who tanks what and who heals which tank; who heals which tank on trash and who crowd controls
which marker. Every group has a free-form notes box, and the sheet has notes for the whole raid. A sheet has its own
number, its own roster from a Raid-Helper export, and can be shared with the night's raiders on the Raid page or posted
to Discord as a picture with the Toad Bot.

## Where it lives

| | Where | Who |
| --- | --- | --- |
| The editor | `/officers/nights/{day}/assignments/`, linked from the night's officer section and its Raid page | That night's officers, global officers, super admins (`manage_assignments`) |
| Shared sheets, read only | The night's Raid page, "Assignments" | That night's trials and raiders (`view_assignments`); officers also see their unshared sheets there, marked |
| A sheet's picture | `/postassigns` on the Toad Bot, or "Open the picture it posts" in the editor | That night's officers |

Nights are kept apart: a Sunday officer cannot see, change or post Wednesday's sheets, and a Sunday raider cannot read
them. Every route is under `/api/days/{day}/assignments` and checks the night in the path.

## A sheet

1. **Start a sheet** with a title (the raid or boss it is for), empty or as a copy of another of the night's sheets.
   A copy takes the groups, notes and roster, and starts unshared.
2. **Load the roster** from a Raid-Helper export (below). Its names come up as officers type, in their class colours.
   Anyone else can be typed in too: a roster is a helper, not a rule.
3. **Fill in the groups.** Each line is a person, what they are given (a judgement, a curse, a tank, a target, "1st"
   for a misdirect rotation) and, where the group takes one, a raid marker. "Fill from roster" adds the roster's
   paladins to Judgements, warlocks to Curses and Soulstones, hunters to the misdirect rotation, kickers (rogues,
   warriors, shamans, mages) to Kicks, druids to Innervates, tanks to Tank assignments, healers to the healing groups
   and crowd controllers to Crowd control. Blank lines are dropped on save.
4. **Share it** ("Show it to the night's raiders") and save. Until then only officers see it.

A night holds up to 30 sheets; delete old ones from the editor. Two officers editing the same sheet do not overwrite
each other: a save made from an older copy is refused ("Reload to see their changes"), and the newer one is kept.

| Group | A line is | Marker |
| --- | --- | --- |
| Judgements | Paladin, judgement | |
| Curses | Warlock, curse | |
| Soulstones | Warlock, on whom | |
| Misdirect rotation | Hunter, on whom or their place in the rotation | |
| Kicks, Backup kicks | Kicker, target | Yes |
| Innervates | Druid, on whom | |
| Tank assignments | Tank, target | Yes |
| Tank healing | Healer, tank | Yes |
| Trash healing | Healer, tank | Yes |
| Crowd control | Who, how (Sheep, Shackle, Banish...) | Yes |

The groups are a catalogue in the API (`toads_api/assignments/catalog.py`) and the web app (`$lib/assignments.ts`),
kept in step by `services/api/tests/test_assignments.py`. Adding a group needs no migration; never rename a group's id.

## The roster

Raid-Helper's composition tool and its events export the sign-up as JSON. Load the file onto a sheet either way:

- in the editor, **Load a Raid-Helper export**, or
- on Discord, `/raidhelper roster night:<night> sheet:<number> export:<file>` as one of that night's officers.

Every sign-up still coming becomes a roster entry with the name they signed up as and the class, spec and role it reads
as (the same reading as `/raidhelper import`, docs/toad-bot.md "How a seat is read"). That includes sign-ups not
confirmed yet, so a sheet can be planned while sign-ups are in flight: a composition seat not confirmed, or an event
sign-up that is tentative, late or queued. Those are marked "not confirmed yet" (a ? beside the name in the editor);
load the export again once they confirm. Open seats, benched, absent, declined and doubled sign-ups are left out and
listed with the reason. `/raidhelper import` still takes confirmed sign-ups only. Loading a new export replaces the roster
and leaves the assignments as they are. Unlike `/raidhelper import`, nobody needs to be in the Discord server or on the
hub, and no member's specs change.

## Posting to Discord

`/postassigns night:<night> sheet:<number>` posts the sheet in the channel the command is used in. The sheet option
lists the night's sheets as you type (number and title). The hub draws the picture: the sheet's title and night, its
notes, then each section's groups with names in class colours and the raid markers drawn beside them. A refusal ("Only
that night's officers can post its assignments") is shown to the officer alone. The post goes out as the command's own
reply, so the bot needs no channel permission beyond what slash commands already have.

The bot calls the hub with the hub service token as the officer who used the command (`TOAD_BOT_ACTING_PATHS` in
`rbac/deps.py`); the hub reads their roles from Discord, so the bot can do nothing they cannot.

## API

| Route | Who |
| --- | --- |
| `GET /api/days/{day}/assignments` | `view_assignments`: officers get every sheet and `can_edit: true`, raiders the shared ones |
| `POST /api/days/{day}/assignments` `{title, copy_of?}` | `manage_assignments` |
| `PUT /api/days/{day}/assignments/{id}` `{revision, title, shared, notes, groups}` | `manage_assignments`; 409 when `revision` is stale |
| `DELETE /api/days/{day}/assignments/{id}` | `manage_assignments` |
| `POST /api/days/{day}/assignments/{id}/roster` (a Raid-Helper export) | `manage_assignments` |
| `GET /api/days/{day}/assignments/{id}/image.png` | `manage_assignments` |

Stored in `assignment_sheets` (migration 0047): the groups and the roster are JSON the API validates. Audited as
`assignments.add`, `assignments.save`, `assignments.roster` and `assignments.remove`.
