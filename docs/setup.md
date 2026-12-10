# First sign-in setup

`/setup` gathers what the officers need about a member as soon as they reach the hub (REQ-HUB-ME-007): their main,
their primary and secondary spec, their alts and their professions.

## Who sees it

- Sign-in sends a trial, raider or officer to `/setup` instead of the hub home until they
  press **Finish and hop in** (`members.setup_done_at`). A sign-in that asked to return somewhere (`/recruit`) still
  returns there, and members with no raid night role go to the hub as before. `/api/session` says `needs_setup`.
- Everyone meets it once, existing members included: migration 0035 leaves `setup_done_at` empty for all.
- Anyone can rerun it from the account menu (**Your setup**) or the link at the foot of Me. Every signed-in member,
  raid night role or not, may use it to add their characters (Leigh, 2026-12-10: most alts never raid); a claim from a
  member with no night waits for the global tier (`/api/admin/claims`).
- It is open to raiders during the launch hold (`OPEN_TO_MEMBERS_EXACT` in `apps/web/src/lib/launch.ts`).

## The welcome

The page opens with Gail, the bank toad, beside a note signed by Gally (_gallagher) and the officers. The wording is `WELCOME` in
`apps/web/src/lib/setup.ts`; officers change it there in a PR. Toads and the Pond, never frogs.

## Characters

- A character the guild's logs know is claimed through the ordinary claim routes, with the usual rules: a name that
  matches the member's Discord nickname is approved at once for a member on a raid night (or a global officer),
  anything else waits on the claims panel of their raid nights, or the global officers' for a member with none (a
  Discord nickname anyone can change is no proof without a night).
- A character the logs have not seen (a new alt, or a main that has not raided with us) is named by hand: its first
  name, its last name if it has one (WoW Forever names can be two words), and its class (`POST
  /api/me/setup/characters`, table `declared_characters`). After a logs fresh start (ADMIN_GUIDE.md section 14) the
  search is empty, so this is how everyone adds their characters.
- **Match to raid logs** (REQ-HUB-ME-010). Each character named by hand on setup, main or alt, has a **Match to raid
  logs** button that runs the matching for that character at once and says what it found: claimed (its raids and
  stats show on Me once the claim is approved), not in the logs yet, a name that could be two characters, or one
  someone else holds.
- **Matching to the logs** (REQ-HUB-ME-009). After each sync the scheduler's `match-characters` job asks the hub
  (`POST /api/worker/declared-characters/match`) to turn every member's named characters the logs now know into
  claims, with the usual claim rules and the usual notice to #officers; a visit to setup does the same for that member.
  A name matches ignoring case, accents, width and spacing, and a `-Realm` ending (as Warcraft Logs writes Name-Realm)
  is dropped, since the guild's logs store characters by name alone: "lily pad-Spineshatter" finds Lily Pad. When
  accents alone tell two logged characters apart (Hopscotch and Höpscotch), only the exact spelling matches, and a
  name that could be either stays named for the member to pick from the search. One someone else already holds stays
  named, for an officer to sort out. A matched claim is approved at once only when it matches the member's Discord
  nickname exactly, as at the claim route; anything else waits on the claims panel.
- **The first main is the member's to name** (`POST /api/me/setup/main`, or `main: true` on a named character) while
  they hold no approved character but that one. It sets `members.main_character_id`, which Me honours once the claim is
  approved, so an alt approved first by nickname never becomes the main by accident. After that, the main changes only
  by a main swap the officers approve (docs/me.md).
- Specs and professions are the same cards as on Me (`SpecsCard`, `/api/me/specs`; `ProfessionsCard`,
  `/api/me/professions`).

## Routes

| Route | What it does |
| --- | --- |
| `GET /api/me/setup` | done, the main as setup shows it, named characters, whether the first main is still open |
| `POST /api/me/setup/characters` | name a character by name and class: claimed at once if the logs know it |
| `DELETE /api/me/setup/characters/{id}` | drop a named character |
| `POST /api/me/setup/main` | make a character just claimed the first main |
| `POST /api/me/setup/done` | finish setup |
| `POST /api/me/setup/characters/{id}/match` | "Match to raid logs": look for one named character in the logs now; answers `claimed`, `not_in_logs`, `ambiguous` or `held` |
| `POST /api/worker/declared-characters/match` | the worker, with the service token: claim every member's named characters the logs now know |

The member routes need `claim_character`, which every member holds, and act on the caller's own member id.
