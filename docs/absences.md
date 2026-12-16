# Absences and the Raid page

Raiders add, change and delete the raid nights they will miss on their **Me** page (`/me`, the Your absences section),
each with a note, and each raid night's officers see the team's upcoming absences in one place: the officers'
**Calendar** (`/officers/calendar`) and each night's officer section (`/officers/nights/{day}`), which the officer
desk on the **Raid** page (`/raid`) links to. Old `/calendar` links land on
Me.

## Who sees what

| Who | Raid page | Me, Your absences | Officers, Calendar |
| --- | --- | --- | --- |
| Member with no raid role | "not on a raid team yet" | nothing to report | not shown |
| Trial or raider | their own team's night (both, if on both teams) | add, change and delete their own | not shown |
| Raid-day officer | their night, plus the officer desk linking to its officer section | the same | their night's team absences |
| Global officer, super admin | every night, with a switcher, and the officer desk on each linking to that night's section | the same | every night's, with a switcher |

The web app only chooses what to render; the API checks every call (REQ-HUB-ABSENCE-002, -003).

## API

| Route | Permission | What |
| --- | --- | --- |
| `GET /api/me/absences` | `view_guild_raids` | the caller's absences that have not ended, soonest first |
| `POST /api/days/{day}/absences` | `report_absence` on `{day}` | report one: `first_date`, optional `last_date`, and `note` |
| `POST /api/days/{day}/members/{member_id}/absences` | `manage_absences` on `{day}` | an officer adds one for a member on that team's roster, with the same body and rules; it records who added it |
| `PUT /api/days/{day}/absences/{id}` | `report_absence` on `{day}` | change the dates or note of one of the caller's own on that team; anyone else's, or one already over, answers 404 |
| `DELETE /api/me/absences/{id}` | `report_absence` | cancel one of the caller's own; anyone else's answers 404 |
| `GET /api/days/{day}/absences` | `view_absences` on `{day}` | the next 8 nights with who is away, and every upcoming absence |
| `GET /api/days/{day}/absences/raid-helper` | `view_absences` on `{day}` | `{"configured": bool}`: whether the hub holds Raid-Helper's API key |
| `POST /api/days/{day}/absences/raid-helper/plan` | `view_absences` on `{day}` | `{"event": link or id}`: who sending would sign off, changing nothing |
| `POST /api/days/{day}/absences/raid-helper/send` | `manage_absences` on `{day}` | sign them off on the event; each sign-off says `sent`, `unchanged` or `failed` with Raid-Helper's reason |

`report_absence` is held by trials and up on their own raid day, so a member reports only for a team they are on.
`view_absences` and `manage_absences` are officer permissions, scoped to the raid day in the path like every officer
power.
`/api/session` also returns `day_names`, every configured raid day's name, for the Raid page's switcher.

## Rules

- An absence covers a run of dates on one team, both ends included. Its nights are the dates in the run that fall on
  the raid day's weekday, read from the day's `name` in `config/raid_days.yaml` (or `weekdays` in
  `raid_sheets.yaml`). A day whose name names no weekday still takes absences; it just lists no nights.
- It must start today or later, end on or after it starts, span under 92 days, start within a year, and hold at least
  one raid night. A member may hold at most 20 upcoming absences per team, none overlapping on the same team.
- Every absence carries a note (up to 200 characters, not blank), shown only to that night's officers. A change
  follows the same rules, and an absence never overlaps itself.
- Absences live in hub-db's `member_absences` table (migration 0016). They are a member's own word, so they are not on
  the audit log, and ended ones are kept but no longer listed.

## Adding an absence for someone

A night's officers can add an absence for any member on that night's roster (the members holding its Discord role,
signed in to the hub or not), from **Add an absence for a raider** in the night's officer section: pick the raider,
the dates and a note. The same rules apply as for a member's own, and the member sees it on Me with "Added by" and the
officer's name, and can change or cancel it like their own. The officers' lists show who added it too. The column is
`member_absences.added_by` (migration 0049).

## Raid-Helper

Raid-Helper (raid-helper.dev, the sign-up bot) has no import for sign-ups, so the hub signs absences off through
Raid-Helper's API instead (REQ-HUB-ABSENCE-007, -008). In each night's officer section, under **Every absence ahead**,
**Sign off on Raid-Helper** takes the link to that night's Raid-Helper event (the raid-helper.dev event link, the
Discord link to its post, or the bare id):

1. **Check** reads the event and lists everyone on the team with an absence covering its date: *Signs up as Absence*
   for someone who has not answered the event, *Answered as Tank; left as it is* for someone who signed up in another
   class, *Already Absence* for someone already there. Nothing changes on Raid-Helper.
2. **Sign off N raiders** sends it. Each line then says what happened; one Raid-Helper refusal (for example an event
   whose template has Absence turned off) is reported without stopping the rest. Sending again changes nothing.

The hub only ever adds a sign-up for someone who has not answered the event. It never changes or removes a sign-up:
if a member with an absence signs up anyway, their own answer stands (Leigh, 2026-12-16).

The event must be on this Discord server (an event that does not say which server is refused), not yet started and on one of the team's raid nights (its start in the raid
days' timezone falls on the team's weekday); anything else is refused with the reason. The sign-up goes in with the
member's Discord id, `notify: false`, and the reason "Absence reported on the toads hub"; the member's own note never
leaves the hub.

Setup: a Discord server admin runs `/apikey` with Raid-Helper and puts the key in `TOADS_RAID_HELPER_API_KEY` on the API
(`services/api/.env`, restart the API). The key only works on this server's events, and `/apikey` again replaces it.
Without it, the panel says Raid-Helper is not connected. The client is `toads_api.raid_helper_api` (Raid-Helper API
v4, `TOADS_RAID_HELPER_API_BASE`); tests use `toads_api.testing.fake_raid_helper`.

## Launch hold

The hold was lifted for the Forever launch on 4 November 2026. While it was on, Raid and Me stayed open to every
signed-in member (`apps/web/src/lib/launch.ts`) and a raider's Me showed only their absences, since absences help the
officers plan before launch too; Me's claim and settings pages stayed held. A build with `LAUNCH_HOLD=1` restores that.

## Raids & Logs is now Logs

The analysed raids page moved from `/raids` to `/logs`. Old `/raids` and `/raids/{id}` links redirect.
