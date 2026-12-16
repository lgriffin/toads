# Crafter Corner

Members list the high end items they can craft on **Me**, inside "Your professions" (Your high end crafts), and every
signed-in member searches those lists on **Hub › Crafter Corner** (`/crafters`) to find someone to make an item for
them.
Requirements: REQ-HUB-PROF-008 to 010 in `tests/features/hub_prof.feature`.

## Listing what you can craft

A member searches the item catalogue by name (`GET /api/crafts/items?q=`, at least two letters) and adds an item to
their list (`PUT /api/me/crafts/{item_id}`). The catalogue is the loot list's: LibItemDB's WoW Forever items with
Classic's filling the gaps (`toads_api.loot.catalogue`, [docs/loot.md](loot.md) "Item data"), so search ranks the same
way, whole-name matches first and then the best quality and item level. An item outside the catalogue is refused.

Each listed item can carry:

- the profession that makes it, from the crafting professions on Me's list (not Herbalism, Skinning or Fishing, which
  make nothing). It need not be one the member lists on Me, but if it is, searchers see their skill and specialisation
  with it;
- a note of up to 200 characters in their own words ("Bring the mats", "Recipe is on my alt Ribbit").

`PUT` again changes the profession and note and keeps when it was first listed; `DELETE /api/me/crafts/{item_id}`
takes it off. A member lists up to 100 items, room for a main and a few alts. The /me routes always act on the
caller's own member id from the session.

## Searching

`GET /api/crafters?q=&profession=` answers with every listed item whose name holds each word of `q` (any order, case
set aside), each with the members who can craft it. With no `q` it lists everything, and `profession` narrows it to one
profession's items. Items come best match first, then by quality and item level; within an item the guild's crafters
for that profession ([docs/professions.md](professions.md)) come first, then the highest skill, then by name. Search
matches the catalogue's current name for an item (the listed name if the catalogue dropped it).

The hub keeps no record of who is still in the Discord server, so a member who leaves keeps their listings until they
are taken off (as with their professions). An item a newer catalogue drops stays on its members' lists and can still
be edited, but nobody can newly list it.

Any signed-in member may search and list, on a raid night or not (`VIEW_GUILD_RAIDS`), so socials and alts' owners can
find crafters too. Listing is a member's own business, so nothing here goes on the audit log.

## Storage

hub-db table `member_crafts` (member, item id, the item's name when listed, optional profession and note, when added),
migration **0048**. The item's name is kept so a listing still reads if a newer catalogue drops the item; the page
then shows it without a quality. Code: `toads_api.crafts` (repository, service, sql, routes); web
`apps/web/src/lib/crafts.ts`, `CraftsCard.svelte` on Me and `routes/crafters`, with the preview's
`lib/preview/crafts-fake.ts`.
