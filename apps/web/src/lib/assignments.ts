/**
 * Raid assignments (docs/assignments.md): each raid night's officers keep assignment sheets (who judges, curses,
 * soulstones, misdirects, kicks and innervates; who heals which tank; who tanks and crowd controls what), each with its
 * own roster from a Raid-Helper export and a number the Toad Bot's /postassigns takes. The night's raiders read the
 * sheets its officers share on the Raid page. The hub's routes are under /api/days/{day}/assignments and check every
 * call; this page only hides what a viewer cannot do.
 */
import { ApiError, call, type Fetch } from './api';
import { CLASSES, type Role } from './comp';

export const TITLE_LIMIT = 120;
export const ROWS_LIMIT = 40;
export const WHO_LIMIT = 40;
export const TO_LIMIT = 60;
export const GROUP_NOTES_LIMIT = 1000;
export const NOTES_LIMIT = 2000;

/** A sheet's sections, top to bottom. Kept in step with the API's catalog.py by test_assignments.py. */
export const SECTIONS: readonly { id: string; name: string }[] = [
  { id: 'raid', name: 'Raid-wide assignments' },
  { id: 'tanks', name: 'Tanks and tank healing' },
  { id: 'trash', name: 'Trash assignments' }
];

/** The in-game raid target markers, in the game's own order. */
export const MARKERS: readonly { id: string; name: string }[] = [
  { id: 'star', name: 'Star' },
  { id: 'circle', name: 'Circle' },
  { id: 'diamond', name: 'Diamond' },
  { id: 'triangle', name: 'Triangle' },
  { id: 'moon', name: 'Moon' },
  { id: 'square', name: 'Square' },
  { id: 'cross', name: 'Cross' },
  { id: 'skull', name: 'Skull' }
];

export interface GroupSpec {
  id: string;
  section: string;
  name: string;
  /** The heading over a row's person. */
  who: string;
  /** The heading over what they are given; null when a row is only a person. */
  to: string | null;
  marker: boolean;
  /** Who "Fill from roster" adds: these classes, or these roles. */
  classes: readonly string[];
  roles: readonly Role[];
}

const KICKERS = ['rogue', 'warrior', 'shaman', 'mage'];
const CC = ['mage', 'priest', 'warlock', 'rogue', 'hunter', 'druid'];
const g = (
  id: string,
  section: string,
  name: string,
  who: string,
  to: string | null,
  marker: boolean,
  classes: string[] = [],
  roles: Role[] = []
): GroupSpec => ({ id, section, name, who, to, marker, classes, roles });

/** Every group, in the order a sheet shows them. Ids are stored: never rename one. */
export const GROUPS: readonly GroupSpec[] = [
  g('judgements', 'raid', 'Judgements', 'Paladin', 'Judgement', false, ['paladin']),
  g('curses', 'raid', 'Curses', 'Warlock', 'Curse', false, ['warlock']),
  g('soulstones', 'raid', 'Soulstones', 'Warlock', 'On', false, ['warlock']),
  g('misdirects', 'raid', 'Misdirect rotation', 'Hunter', 'On', false, ['hunter']),
  g('kicks', 'raid', 'Kicks', 'Kicker', 'Target', true, KICKERS),
  g('backup_kicks', 'raid', 'Backup kicks', 'Kicker', 'Target', true, KICKERS),
  g('innervates', 'raid', 'Innervates', 'Druid', 'On', false, ['druid']),
  g('tanks', 'tanks', 'Tank assignments', 'Tank', 'Target', true, [], ['tank']),
  g('tank_healing', 'tanks', 'Tank healing', 'Healer', 'Tank', true, [], ['healer']),
  g('trash_healing', 'trash', 'Trash healing', 'Healer', 'Tank', true, [], ['healer']),
  g('crowd_control', 'trash', 'Crowd control', 'Who', 'How', true, CC)
];

export interface AssignmentRow {
  who: string;
  to: string;
  /** A MARKERS id, or "". */
  marker: string;
}

export interface AssignmentGroup {
  rows: AssignmentRow[];
  notes: string;
}

export interface RosterEntry {
  name: string;
  wow_class: string;
  spec: string;
  role: Role;
  /** False while their Raid-Helper sign-up is not confirmed yet (tentative, late, queued or an unconfirmed seat). */
  confirmed: boolean;
}

export interface AssignmentSheet {
  /** The number officers give the Toad Bot's /postassigns. */
  id: number;
  raid_day: string;
  title: string;
  /** On the night's Raid page for its raiders. */
  shared: boolean;
  notes: string;
  /** Only groups with something in them, by group id. */
  groups: Record<string, AssignmentGroup>;
  roster: RosterEntry[];
  roster_source: string;
  roster_imported_at: string | null;
  revision: number;
  updated_by: string | null;
  updated_at: string;
}

export interface NightSheets {
  raid_day: string;
  /** The night's officers: they see every sheet and may change them. */
  can_edit: boolean;
  sheets: AssignmentSheet[];
}

export interface SheetChanges {
  revision: number;
  title: string;
  shared: boolean;
  notes: string;
  groups: Record<string, AssignmentGroup>;
}

export interface RosterImport {
  sheet: AssignmentSheet;
  skipped: { name: string; reason: string }[];
}

/** What the assignments pages talk to: the hub, or the preview's in-browser fake. */
export interface AssignmentsBackend {
  sheets(day: string): Promise<NightSheets>;
  create(day: string, title: string, copyOf?: number): Promise<AssignmentSheet>;
  save(day: string, id: number, changes: SheetChanges): Promise<AssignmentSheet>;
  remove(day: string, id: number): Promise<void>;
  roster(day: string, id: number, raidHelperExport: unknown): Promise<RosterImport>;
  /** Where the sheet's picture (what /postassigns posts) can be opened; null where there is none. */
  imageUrl(day: string, id: number): string | null;
}

const base = (day: string) => `/api/days/${encodeURIComponent(day)}/assignments`;
const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });

export function hubAssignments(f: Fetch = fetch): AssignmentsBackend {
  return {
    sheets: (day) => call<NightSheets>(f, base(day)),
    create: (day, title, copyOf) =>
      call<AssignmentSheet>(f, base(day), json('POST', copyOf ? { title, copy_of: copyOf } : { title })),
    save: (day, id, changes) => call<AssignmentSheet>(f, `${base(day)}/${encodeURIComponent(id)}`, json('PUT', changes)),
    remove: (day, id) => call<void>(f, `${base(day)}/${encodeURIComponent(id)}`, { method: 'DELETE' }),
    roster: (day, id, raidHelperExport) =>
      call<RosterImport>(f, `${base(day)}/${encodeURIComponent(id)}/roster`, json('POST', raidHelperExport)),
    imageUrl: (day, id) => `${base(day)}/${encodeURIComponent(id)}/image.png`
  };
}

const COLOURS = new Map(CLASSES.map((c) => [c.id, c.colour]));

/** The class colour of a name on the roster (any case), or null when the roster does not hold it. */
export function colourOf(roster: readonly RosterEntry[], name: string): string | null {
  const wanted = name.trim().toLowerCase();
  if (!wanted) return null;
  const entry = roster.find((e) => e.name.toLowerCase() === wanted);
  return entry ? (COLOURS.get(entry.wow_class) ?? null) : null;
}

/** The roster's names the group's "Fill from roster" adds, in roster order, leaving out anyone already in it. */
export function fillFromRoster(spec: GroupSpec, roster: readonly RosterEntry[], rows: readonly AssignmentRow[]): AssignmentRow[] {
  const have = new Set(rows.map((r) => r.who.trim().toLowerCase()));
  const fits = (e: RosterEntry) => spec.classes.includes(e.wow_class) || spec.roles.includes(e.role);
  const added = roster
    .filter((e) => fits(e) && !have.has(e.name.toLowerCase()))
    .map((e) => ({ who: e.name, to: '', marker: '' }));
  return [...rows.filter((r) => r.who.trim() || r.to.trim() || r.marker), ...added].slice(0, ROWS_LIMIT);
}

/** Every group's rows and notes for editing: the sheet's own, and an empty one for each group it does not use yet. */
export function editableGroups(sheet: Pick<AssignmentSheet, 'groups'>): Record<string, AssignmentGroup> {
  return Object.fromEntries(
    GROUPS.map((spec) => {
      const own = sheet.groups[spec.id];
      return [spec.id, { rows: own ? own.rows.map((r) => ({ ...r })) : [], notes: own?.notes ?? '' }];
    })
  );
}

/** Only the groups worth sending: blank lines dropped, empty groups left out. */
export function filledGroups(groups: Record<string, AssignmentGroup>): Record<string, AssignmentGroup> {
  const out: Record<string, AssignmentGroup> = {};
  for (const spec of GROUPS) {
    const group = groups[spec.id];
    if (!group) continue;
    const rows = group.rows
      .map((r) => ({ who: r.who.trim(), to: spec.to ? r.to.trim() : '', marker: spec.marker ? r.marker : '' }))
      .filter((r) => r.who || r.to || r.marker);
    const notes = group.notes.trim();
    if (rows.length || notes) out[spec.id] = { rows, notes };
  }
  return out;
}

/** The groups of one section that a sheet uses, in catalogue order, for the read-only view. */
export function sectionGroups(sheet: Pick<AssignmentSheet, 'groups'>, section: string): { spec: GroupSpec; group: AssignmentGroup }[] {
  return GROUPS.filter((s) => s.section === section && sheet.groups[s.id]).map((spec) => ({ spec, group: sheet.groups[spec.id] }));
}

/** The JSON in a Raid-Helper export file, or null when it is not a JSON object. */
export function readExport(text: string): Record<string, unknown> | null {
  try {
    const data: unknown = JSON.parse(text.replace(/^﻿/, ''));
    return data && typeof data === 'object' && !Array.isArray(data) ? (data as Record<string, unknown>) : null;
  } catch {
    return null;
  }
}

/** What to tell an officer when an assignments call fails. */
export function assignmentsError(e: unknown): string {
  if (!(e instanceof ApiError)) return 'Something went wrong; try again.';
  switch (e.status) {
    case 401:
      return 'Sign in again to use the assignments.';
    case 403:
      return 'Only this raid night’s officers can change its assignments.';
    default:
      return e.message || 'Something went wrong; try again.';
  }
}
