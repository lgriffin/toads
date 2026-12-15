/**
 * The preview's find a crafter: a handful of catalogue items and what sample members can craft, kept in the browser
 * only, so Me's crafts card and the Find a Crafter page work on GitHub Pages with no hub behind it. Changes last until
 * the page reloads.
 */
import { ApiError } from '$lib/api';
import type { CraftsBackend, ItemCrafters, MyCraft } from '$lib/crafts';
import { fold, matches } from '$lib/crafts';
import type { CatalogueItem } from '$lib/loot';

const AT = '2026-12-01T18:00:00Z';

const item = (id: number, name: string, quality: number, item_level: number, slot = 'INVTYPE_NON_EQUIP_IGNORE'): CatalogueItem => ({
  id,
  name,
  quality,
  item_level,
  slot,
  flavour: 'Forever'
});

const CATALOGUE: CatalogueItem[] = [
  item(13510, 'Flask of the Titans', 1, 60),
  item(13512, 'Flask of Supreme Power', 1, 60),
  item(13513, 'Flask of Chromatic Resistance', 1, 60),
  item(13511, 'Flask of Distilled Wisdom', 1, 60),
  item(12360, 'Arcanite Bar', 2, 55, ''),
  item(12784, 'Arcanite Reaper', 3, 63, 'INVTYPE_2HWEAPON'),
  item(12640, 'Lionheart Helm', 4, 61, 'INVTYPE_HEAD'),
  item(15138, 'Onyxia Scale Cloak', 3, 60, 'INVTYPE_CLOAK'),
  item(16979, 'Flarecore Gloves', 4, 66, 'INVTYPE_HAND'),
  item(14154, 'Truefaith Vestments', 4, 65, 'INVTYPE_ROBE'),
  item(18282, 'Core Marksman Rifle', 4, 70, 'INVTYPE_RANGEDRIGHT'),
  item(10588, 'Goblin Rocket Helmet', 3, 52, 'INVTYPE_HEAD'),
  item(16207, 'Runed Arcanite Rod', 2, 55, '')
];

interface Listing {
  member_id: number;
  member_name: string;
  item_id: number;
  profession: string | null;
  skill: number | null;
  note: string | null;
  guild_crafter: boolean;
}

/** Hopscotch, the preview visitor, is member 1 and the guild's alchemist. */
const ME = { member_id: 1, member_name: 'Hopscotch' };

const OTHERS: Listing[] = [
  { member_id: 2, member_name: 'Lilypadd', item_id: 14154, profession: 'tailoring', skill: 300, note: 'Bring the Mooncloth', guild_crafter: false },
  { member_id: 2, member_name: 'Lilypadd', item_id: 16979, profession: 'tailoring', skill: 300, note: null, guild_crafter: false },
  { member_id: 3, member_name: 'Ribbit', item_id: 12640, profession: 'blacksmithing', skill: 300, note: 'Have the plans', guild_crafter: true },
  { member_id: 3, member_name: 'Ribbit', item_id: 12784, profession: 'blacksmithing', skill: 300, note: null, guild_crafter: true },
  { member_id: 3, member_name: 'Ribbit', item_id: 12360, profession: 'alchemy', skill: 250, note: 'Transmute on cooldown, ask early', guild_crafter: false },
  { member_id: 4, member_name: 'Bogwort', item_id: 18282, profession: 'engineering', skill: 300, note: null, guild_crafter: false },
  { member_id: 4, member_name: 'Bogwort', item_id: 10588, profession: 'engineering', skill: 300, note: 'Goblin engineer', guild_crafter: false },
  { member_id: 5, member_name: 'Croak', item_id: 13510, profession: 'alchemy', skill: 285, note: null, guild_crafter: false }
];

const facts = (id: number) => {
  const found = CATALOGUE.find((i) => i.id === id);
  return { id, name: found?.name ?? `Item ${id}`, quality: found?.quality ?? -1, item_level: found?.item_level ?? 0 };
};

export function previewCraftsBackend(): CraftsBackend {
  let mine: MyCraft[] = [
    { item: facts(13510), profession: 'alchemy', note: 'Bring the mats, I have the recipe', added_at: AT },
    { item: facts(13512), profession: 'alchemy', note: null, added_at: AT }
  ];
  const sorted = () => [...mine].sort((a, b) => a.item.name.localeCompare(b.item.name));

  return {
    mine: async () => sorted(),
    search: async (query) => {
      if (fold(query).length < 2) throw new ApiError(422, 'Search with at least 2 letters');
      return CATALOGUE.filter((i) => matches(i.name, query)).sort((a, b) => b.quality - a.quality || b.item_level - a.item_level);
    },
    put: async (itemId, profession, note) => {
      if (!CATALOGUE.some((i) => i.id === itemId)) throw new ApiError(404, 'That item is not in the item catalogue');
      const had = mine.find((c) => c.item.id === itemId);
      const next: MyCraft = { item: facts(itemId), profession, note: note.trim() || null, added_at: had?.added_at ?? new Date().toISOString() };
      mine = [...mine.filter((c) => c.item.id !== itemId), next];
      return next;
    },
    remove: async (itemId) => {
      if (!mine.some((c) => c.item.id === itemId)) throw new ApiError(404, 'You do not list that item');
      mine = mine.filter((c) => c.item.id !== itemId);
    },
    find: async (query, profession) => {
      if (query.trim() && fold(query).length < 2) throw new ApiError(422, 'Search with at least 2 letters');
      const listings: Listing[] = [
        ...OTHERS,
        ...mine.map((c) => ({ ...ME, item_id: c.item.id, profession: c.profession, skill: c.profession === 'alchemy' ? 300 : null, note: c.note, guild_crafter: c.profession === 'alchemy' }))
      ].filter((l) => (!profession || l.profession === profession) && (!query.trim() || matches(facts(l.item_id).name, query)));
      const byItem = new Map<number, Listing[]>();
      for (const l of listings) byItem.set(l.item_id, [...(byItem.get(l.item_id) ?? []), l]);
      const found: ItemCrafters[] = [...byItem.entries()].map(([id, ls]) => ({
        item: facts(id),
        crafters: ls
          .map(({ item_id: _, ...c }) => ({ ...c, specialisation: null }))
          .sort((a, b) => Number(b.guild_crafter) - Number(a.guild_crafter) || (b.skill ?? 0) - (a.skill ?? 0) || a.member_name.localeCompare(b.member_name))
      }));
      return found.sort((a, b) => b.item.quality - a.item.quality || b.item.item_level - a.item.item_level || a.item.name.localeCompare(b.item.name));
    }
  };
}

/** The one the preview's pages share, so a change on Me shows on Find a Crafter until the page reloads. */
export const previewCrafts = previewCraftsBackend();
