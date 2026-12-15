/**
 * Find a crafter (docs/crafters.md): each member lists on Me the items they can craft, picked from the hub's item
 * catalogue, and any signed-in member searches everyone's lists to find someone to make an item for them.
 */
import { ApiError, call, type Fetch } from './api';
import type { CatalogueItem } from './loot';
import { PROFESSIONS } from './professions';

export const NOTE_LIMIT = 200;
/** How many items one member may list; the hub refuses more. */
export const MAX_CRAFTS = 100;
/** The hub refuses a search shorter than this. */
export const MIN_QUERY = 2;

/** Gathering skills make nothing, so an item cannot be put down to them (the hub's `GATHERING`). */
export const GATHERING = ['herbalism', 'skinning', 'fishing'];
export const CRAFTING_PROFESSIONS = PROFESSIONS.filter((p) => !GATHERING.includes(p.id));

export interface CraftItem {
  id: number;
  name: string;
  /** 0 poor ... 5 legendary; -1 when the catalogue no longer knows the item. */
  quality: number;
  item_level: number;
}

export interface MyCraft {
  item: CraftItem;
  profession: string | null;
  note: string | null;
  added_at: string;
}

export interface CraftCrafter {
  member_id: number;
  member_name: string;
  profession: string | null;
  /** From the member's professions on Me; null when they do not list it or gave no skill. */
  skill: number | null;
  specialisation: string | null;
  note: string | null;
  /** Officers named them the guild's crafter for this profession. */
  guild_crafter: boolean;
}

export interface ItemCrafters {
  item: CraftItem;
  crafters: CraftCrafter[];
}

/** What the Me card and the Find a Crafter page talk to: the hub, or the preview's in-browser fake. */
export interface CraftsBackend {
  mine(): Promise<MyCraft[]>;
  search(query: string): Promise<CatalogueItem[]>;
  put(itemId: number, profession: string | null, note: string): Promise<MyCraft>;
  remove(itemId: number): Promise<void>;
  find(query: string, profession: string): Promise<ItemCrafters[]>;
}

export function hubCrafts(f: Fetch = fetch): CraftsBackend {
  return {
    mine: () => call<MyCraft[]>(f, '/api/me/crafts'),
    search: (query) => call<CatalogueItem[]>(f, `/api/crafts/items?q=${encodeURIComponent(query)}`),
    put: (itemId, profession, note) =>
      call<MyCraft>(f, `/api/me/crafts/${encodeURIComponent(itemId)}`, {
        method: 'PUT',
        body: JSON.stringify({ profession, note })
      }),
    remove: (itemId) => call<void>(f, `/api/me/crafts/${encodeURIComponent(itemId)}`, { method: 'DELETE' }),
    find: (query, profession) => {
      const params = new URLSearchParams();
      if (query.trim()) params.set('q', query.trim());
      if (profession) params.set('profession', profession);
      const qs = params.toString();
      return call<ItemCrafters[]>(f, `/api/crafters${qs ? `?${qs}` : ''}`);
    }
  };
}

/** Folded as the hub folds names: case and the typographic apostrophe set aside, runs of spaces as one. */
export function fold(s: string): string {
  return s.toLocaleLowerCase('en').replaceAll('’', "'").split(/\s+/).filter(Boolean).join(' ');
}

/** Whether an item name holds every word of a query, as the hub's search matches. */
export function matches(name: string, query: string): boolean {
  const q = fold(query);
  const n = fold(name);
  return q.split(' ').every((w) => n.includes(w));
}

/** What to tell a member when a crafts call fails. */
export function craftsError(e: unknown): string {
  if (!(e instanceof ApiError)) return 'Something went wrong; try again.';
  switch (e.status) {
    case 401:
      return 'Sign in again to find a crafter.';
    case 403:
      return 'Only guild members can find a crafter.';
    default:
      return e.message || 'Something went wrong; try again.';
  }
}
