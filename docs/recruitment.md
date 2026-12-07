# Recruitment: raid nights, needs, interview panels and decisions

Applicants pick the night they want to raid (Wednesday, Thursday or Sunday) on the `/recruit` page. The choices
are the raid days in `config/raid_days.yaml`, so a new night shows up once it is configured, with no code change. Each night's
officers choose that night's interview panel from the members of the Toads Discord on **Officers > Recruitment**
(`/officers/recruitment`). When someone applies for Sunday, the Toad Bot opens their private interview room straight
away with the applicant, the Sunday panel and the bot in it, and posts their answers there. Applicants can also name a
primary spec and a dual spec (a second spec of their class they would also play); both are optional, must be specs of
their class from the comp catalogue, and show in the room's answers.

## Recruitment needs

The homepage's **Recruitment** section (above the fastest clears; the hero's "Join us" button scrolls to it) is the
officers' to run. A visitor picks a night (Wednesday, Thursday
or Sunday: the nights in `config/raid_days.yaml`) and sees three groups, Tanks, Healers and Damage, with the specs
that night's officers listed, by class. A class listed for any spec reads "Any spec" (Mage under Damage; a Druid, whose
specs fill every role, under all three groups), and a dual-spec recruit reads "Holy with Retribution dual spec". A
group with nothing listed for the night shows **Full for now**; a night
with nothing listed at all says it is full and to apply anyway. Under it the page invites anyone who only wants to be
social to poke any member of Toads in game for a social invite and come to the pond.

- Each night's officers, global officers and super admins (`MANAGE_RECRUITMENT`, scoped to the raid day in the URL)
  set the list on **Officers > Recruitment**, or in the night's own section (`/officers/nights/{day}`). Another night's
  officers get 403.
- Type to search ("resto sha", "guardian") or pick from the list: the specs are the comp builder's
  (`toads_api/comps/catalog.py`), so a Feral cat and a Guardian bear are separate picks. Each spec is listed once.
- Type a class name on its own ("mage") or pick "Mage (any spec)" to recruit any spec of the class. A class can be
  listed beside one of its specs (Mage, and Fire Mage at high priority).
- Tick **Dual-spec recruit** to name a primary spec and the second spec you want them to play too, of the same class
  (Holy Paladin with Retribution). A listed spec's dual spec can be changed or cleared on its row. A whole class cannot
  be a dual-spec recruit: pick its primary spec first.
- Each spec has a priority. **High** shows as "most wanted" on the homepage; medium and low only order the officers'
  own thinking for now.
- A change shows on the homepage straight away and is on the audit log as `recruitment.needs` with the raid day.
- The `/recruit` page's "What we need right now" card lists the same needs, with the night each is for.



1. The panel of the night the applicant chose.
2. If that night has no panel yet (or the application names no night, as from an older client), the `interviewers`
   list in `config/community.yaml`, as before. An application that names no night is the global tier's alone: no
   night's officers see it on their panels, and its room lets in only the global officer roles.
3. If both are empty, nobody is added automatically: the application waits as **Applied** until an officer opens the
   room from the officer console, and the officers of the nights applied for (plus the global tier) are let in.

The API accepts more than one night in `raid_days`; the room then gets every chosen night's panel. The recruit page
sends exactly one.

## Who sets a panel

That night's officers, global officers and super admins (`MANAGE_RECRUITMENT`, scoped to the raid day in the URL).
The other night's officers cannot see or change it (403). Global officers and super admins see a card for every night.

- Search finds members of the Toads Discord whose username or server nickname starts with what you type. They do not
  need to have signed in to the hub.
- A panel holds at most 10 people. Adding someone checks they are still in the server; adding them twice is refused.
- The panel stores each person's Discord user id, so a renamed account keeps its place. The name shown is their server
  name when they were added.
- Every change is on the audit log: `recruitment.panel_add` and `recruitment.panel_remove`, with the raid day.
- A change applies to the next application. Rooms that are already open keep the people they were opened with.

## Decisions

Above the panels, **Officers > Recruitment** has a Decisions card for each night the officer runs: every application
for that night still waiting on a decision, oldest first, with the answers, a link into the
interview room and the logs.

- **Notes.** Any of the night's officers (and global officers and super admins) can add a note while the applicant
  waits, up to 1000 characters. Notes are for officers only: the applicant never sees them. Once an application is
  decided, notes are closed. They live in `application_notes` (migration 0030) and are audited as `application.note`.
- **Reject** declines the application and the Toad Bot deletes the interview room. The application, its history and
  the notes stay in the hub. The applicant sees "declined" on the recruit page and can apply again after 30 days.
- **Accept** accepts the application for that night (straight from Applied or Interviewing; a trial raid is optional),
  locks the room as before, and the Toad Bot gives the applicant the night's raider roles in Discord and posts a
  welcome in their room. The roles are the night's `raider_roles` in `config/raid_days.yaml` plus any role a super
  admin tied to the night's Toad badge on the Admin page (for example the Wednesday Toad role).
- Both ask for a confirmation that says what will happen, and both are audited (`application.declined`,
  `application.accepted`). A second decision on the same application is refused (409).

The card also lists what was decided in the last 14 days, with what the Toad Bot reported:

| Note from the Toad Bot | Meaning |
| --- | --- |
| `Gave <name> the <night> raider role in Discord.` | Done |
| `No Discord role is set for <night> raiders, so give <name> theirs by hand.` | Neither `raider_roles` nor a Toad badge tie is set for the night |
| `Could not welcome <name> for <night>: The Toad Bot needs Manage Roles, and its own role above the <night> raider role ...` | Move the bot's role up in Server Settings > Roles (ADMIN_GUIDE "Discord permissions for interview rooms"), then give the role by hand |
| `Could not welcome <name> for <night>: They are no longer in the Discord server` | They left before the decision |
| `Could not welcome <name> for <night>: Gave the other roles, but 1 <night> raider role(s) are no longer in the server` | A configured or badge-tied role was deleted in Discord; fix the config or the tie on the Admin page |
| `Could not delete the interview room, so it was locked instead: ...` | The bot lacks Manage Channels there; the applicant can read but not post, and an officer can delete the room by hand |

The bot does not invite anyone to the guild in game: that stays with the officers.

## When a room does not open

The recruit page waits for the Toad Bot after someone applies. Once the room exists it shows **Open your interview
room**, a link straight into it (`https://discord.com/channels/<server>/<room>`, built by the API from
`TOADS_DISCORD_GUILD_ID`). It never links to the invite: an invite drops a member in whichever channel it was made for.

If the bot cannot open the room for a reason retrying will not fix, it says why and the hub keeps that on the
application as `interview_room_error` (migration 0025). The applicant sees it on the page; officers see it in
`GET /api/.../admin/applications`, and asking for the room again (`POST .../interview-room`) clears it. The reasons:

- `The Toad Bot needs Manage Channels, Manage Roles in the Interviews category` (or `in the server`): grant them
  (ADMIN_GUIDE "Discord permissions for interview rooms").
- `The applicant is no longer in the Discord server`.
- `Discord refused: ...`: Discord's own error, such as 403 Missing Permissions, or a full category (Discord allows
  50 channels in one).

A Discord outage or rate limit is not a reason: the job stays in the outbox and the next poll (every 30 seconds) tries
again. The bot logs everything else, starting with a check at startup:

```bash
cd /opt/toads && sudo -u toads docker compose -f infra/docker-compose.prod.yml logs --since 1h bot
```

| Bot log line | Meaning |
| --- | --- |
| `the Toad Bot is in Toads and can open interview rooms` | Startup check passed |
| `the Toad Bot is not in server ... (TOADS_DISCORD_GUILD_ID)` | Wrong server id in `services/bot/.env`, or the bot was never invited |
| `the Toad Bot needs ... to open interview rooms` | Missing permissions, server-wide |
| `cannot read the hub's outbox at ...` | `TOADS_HUB_API_URL` or `TOADS_HUB_SERVICE_TOKEN` in `services/bot/.env` is wrong, or the API is down |
| `interview_category_id ... is not a category` | Fix the id in `config/community.yaml`; rooms open at the top of the channel list until then |
| `outbox job ... failed: ...` | The reason above, also shown on the application |

## API

- `GET /api/public/raid-nights`: the nights the recruit page offers, `[{id, name}]` in `config/raid_days.yaml` order.
- `GET /api/days/{day}/admin/interview-panel`: `{raid_day, interviewers: [{discord_user_id, username,
  display_name}], fallback}`; `fallback` is the community config's `interviewers`, who step in while the panel is
  empty. Discord ids are strings, since they are past what a browser can hold as a number.
- `GET /api/days/{day}/admin/discord-members?q=`: up to 10 server members matching `q` (1 to 32 characters).
- `POST /api/days/{day}/admin/interview-panel` with `{discord_user_id}`: add someone (201 with the panel; 409 if they
  are already on it or it is full; 422 if they are not in the server; 503 if Discord does not answer).
- `DELETE /api/days/{day}/admin/interview-panel/{discord_user_id}`: take someone off (404 if they are not on it).

- `GET /api/public/recruitment`: every night's needs, no login:
  `[{class_name, spec, role, priority, raid_days, secondary_spec}]`. `spec` is empty for any spec of the class, `role`
  is null when the class's specs fill several roles (Druid), and `secondary_spec` names a dual-spec recruit's second
  spec,
  where `raid_days` is the one night the need is for, in `config/raid_days.yaml` night order and then in the order its
  officers listed them. Rows no night's officers can edit (older guild-wide ones, or a spec the comp catalogue lacks)
  are left out.
- `GET /api/days/{day}/admin/recruitment-needs`:
  `{raid_day, needs: [{spec_id, class_name, spec, role, priority, secondary_spec_id, secondary_spec}]}`; `spec_id` is a
  class id ("mage") for any spec of the class.
- `PUT /api/days/{day}/admin/recruitment-needs` with `{needs: [{spec_id, secondary_spec_id?, priority}]}`, where
  `spec_id` is a spec id or a class id: replace the night's list, in that order (422 for an unknown or repeated spec or
  class, or a `secondary_spec_id` that is not another spec of the same class or comes with a class id; an empty list
  says the night is full). Class-only needs are stored with an empty `spec` (and an empty `role` when the class fills
  several), and a dual spec in `secondary_spec` (migration `0046`). Other nights' lists are
  untouched. Needs live in the hub database's `recruitment_needs` table, one row per need with its night in
  `raid_days`. The old guild-wide `PUT /api/admin/recruitment/needs` is gone.

- `GET /api/days/{day}/admin/decisions`: `{raid_day, waiting, decided}`, each a list of `{application, notes,
  decided_at}`; `notes` are `{id, application_id, author_name, body, at}`, with `author_name` null for the Toad Bot.
- `POST /api/days/{day}/admin/applications/{app_id}/notes` with `{body}`: add a note (201; 409 once decided).
- `POST /api/days/{day}/admin/applications/{app_id}/decision` with `{decision: "accept" | "reject"}`: decide (409 if
  already decided or withdrawn; 404 if the application is not for this night).

Panels live in the hub database's `interview_panelists` table (migration 0021). The member search uses Discord's
`GET /guilds/{id}/members/search` with the bot token, which needs the Toad Bot's **Server Members** intent, already on
for interview rooms (ADMIN_GUIDE "Discord permissions for interview rooms").
