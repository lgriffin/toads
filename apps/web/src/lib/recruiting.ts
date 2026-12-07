/**
 * Recruitment needs (docs/recruitment.md "Recruitment needs"): each raid night's officers list the specs the night is
 * recruiting, or a class for any of its specs ("Mage"), on Officers > Recruitment; a spec can be a dual-spec recruit
 * with a second spec of the same class. The homepage shows a visitor the night they pick. A group (tanks, healers,
 * damage) with nothing listed for the night reads "Full for now". The officers' routes are under
 * /api/days/{day}/admin and only that night's officers (and the global tier) may call them; the homepage reads every
 * night's needs at once from /api/public/recruitment.
 */
import { ApiError, call, type Fetch } from './api';
import { CLASSES, SPECS, classOf, specOf, specsOfClass, type Spec, type WowClass } from './comp';
import type { NeedPriority, RecruitmentNeed } from './community';
import { raidNight } from './nights';

export interface NightNeed {
  /** The comp builder's spec id, such as "shaman-restoration", or a class id ("mage") for any spec of the class. */
  spec_id: string;
  class_name: string;
  /** Empty for any spec of the class. */
  spec: string;
  /** Null for any spec of a class whose specs fill several roles (Druid). */
  role: 'Tank' | 'Healer' | 'Melee' | 'Ranged' | null;
  priority: NeedPriority;
  /** A dual-spec recruit's second spec, of the same class. */
  secondary_spec_id?: string | null;
  secondary_spec?: string | null;
}

export interface NightNeeds {
  raid_day: string;
  needs: NightNeed[];
}

export interface NeedPick {
  spec_id: string;
  secondary_spec_id?: string | null;
  priority: NeedPriority;
}

export const PRIORITIES: readonly { id: NeedPriority; label: string }[] = [
  { id: 'high', label: 'High' },
  { id: 'medium', label: 'Medium' },
  { id: 'low', label: 'Low' }
];

/** What the officers' card talks to: the hub, or the preview's in-browser fake. */
export interface NeedsBackend {
  needs(day: string): Promise<NightNeeds>;
  save(day: string, picks: NeedPick[]): Promise<NightNeeds>;
}

const path = (day: string) => `/api/days/${encodeURIComponent(day)}/admin/recruitment-needs`;

export function hubNeeds(f: Fetch = fetch): NeedsBackend {
  return {
    needs: (day) => call<NightNeeds>(f, path(day)),
    save: (day, picks) => call<NightNeeds>(f, path(day), { method: 'PUT', body: JSON.stringify({ needs: picks }) })
  };
}

/** "Restoration Shaman": how players say a spec. */
export function specLabel(spec: Spec): string {
  return `${spec.name} ${classOf(spec.wowClass)?.name ?? spec.wowClass}`;
}

/** The night's list as the picks to save back. */
export const picksOf = (needs: readonly NightNeed[]): NeedPick[] =>
  needs.map((n) => ({ spec_id: n.spec_id, secondary_spec_id: n.secondary_spec_id ?? null, priority: n.priority }));

/** What an officer can list: one spec, or a class for any of its specs. */
export type NeedChoice = { kind: 'spec'; id: string; spec: Spec } | { kind: 'class'; id: string; wowClass: WowClass };

/** "Restoration Shaman", or "Mage (any spec)". */
export function choiceLabel(c: NeedChoice): string {
  return c.kind === 'spec' ? specLabel(c.spec) : `${c.wowClass.name} (any spec)`;
}

/** How a listed need reads: "Mage (any spec)", "Holy Paladin", "Holy Paladin, dual spec Retribution". */
export function needLabel(n: Pick<NightNeed, 'class_name' | 'spec' | 'secondary_spec'>): string {
  if (!n.spec) return `${n.class_name} (any spec)`;
  return n.secondary_spec ? `${n.spec} ${n.class_name}, dual spec ${n.secondary_spec}` : `${n.spec} ${n.class_name}`;
}

/** The classes and specs an officer can still add: each class (for any spec) before its specs, in catalogue order. */
export function choicesLeft(needs: readonly NightNeed[]): NeedChoice[] {
  const listed = new Set(needs.map((n) => n.spec_id));
  const out: NeedChoice[] = [];
  for (const c of CLASSES) {
    if (!listed.has(c.id)) out.push({ kind: 'class', id: c.id, wowClass: c });
    for (const s of SPECS.filter((x) => x.wowClass === c.id && !listed.has(x.id))) out.push({ kind: 'spec', id: s.id, spec: s });
  }
  return out;
}

/** The specs an officer can still add, in catalogue order. */
export function specsLeft(needs: readonly NightNeed[]): Spec[] {
  return choicesLeft(needs).flatMap((c) => (c.kind === 'spec' ? [c.spec] : []));
}

/** The second specs a dual-spec recruit of this spec could have: the rest of its class's specs. */
export function dualSpecsFor(specId: string | null | undefined): Spec[] {
  const spec = specOf(specId);
  return spec ? specsOfClass(spec.wowClass).filter((s) => s.id !== spec.id) : [];
}

function bestMatch<T>(typed: string, choices: readonly T[], label: (c: T) => string): T | undefined {
  const words = typed.trim().toLowerCase().replace(/[()]/g, '').split(/\s+/).filter(Boolean);
  if (!words.length) return undefined;
  const clean = (c: T) => label(c).toLowerCase().replace(/[()]/g, '');
  const exact = choices.find((c) => clean(c) === words.join(' '));
  if (exact) return exact;
  const hits = choices.filter((c) => {
    const parts = clean(c).split(' ');
    return words.every((w) => parts.some((p) => p.startsWith(w)));
  });
  return hits.length === 1 ? hits[0] : undefined;
}

/**
 * The spec an officer typed or picked: its full label ("Restoration Shaman", any case), or text that matches only one
 * spec left ("resto sha", "guardian"). Undefined when it matches none or several.
 */
export function findSpec(typed: string, choices: readonly Spec[]): Spec | undefined {
  return bestMatch(typed, choices, specLabel);
}

/**
 * The spec or class an officer typed or picked: a full label ("Restoration Shaman", "Mage (any spec)"), a bare class
 * name ("mage") for any spec of it, or text that matches only one choice left ("resto sha"). Undefined otherwise.
 */
export function findChoice(typed: string, choices: readonly NeedChoice[]): NeedChoice | undefined {
  const bare = typed.trim().toLowerCase();
  const cls = choices.find((c) => c.kind === 'class' && c.wowClass.name.toLowerCase() === bare);
  return cls ?? bestMatch(typed, choices, choiceLabel);
}

/** What to tell an officer when a needs call fails. */
export function needsError(e: unknown): string {
  if (!(e instanceof ApiError)) return 'Something went wrong; try again.';
  switch (e.status) {
    case 401:
      return 'Sign in again to change what this night is recruiting.';
    case 403:
      return 'Only this raid night’s officers can change what it recruits.';
    default:
      return e.message || 'Something went wrong; try again.';
  }
}

// ------------------------------------------------------------------------------------------------- the homepage

export type GroupId = 'tank' | 'healer' | 'damage';

export interface NeedGroup {
  id: GroupId;
  title: string;
  /** False when the night's officers listed nothing for the group: the homepage says "Full for now". */
  open: boolean;
  /** By class, in the order the officers listed them, each with its specs. A spec named "" is any spec of the class;
   * `dual` is a dual-spec recruit's second spec. */
  classes: { name: string; colour: string; specs: NeedSpec[] }[];
}

export interface NeedSpec {
  name: string;
  priority: NeedPriority;
  dual?: string;
}

/** How a spec reads on the homepage: "Any spec", "Holy", "Holy with Retribution dual spec". */
export function specText(s: NeedSpec): string {
  if (!s.name) return 'Any spec';
  return s.dual ? `${s.name} with ${s.dual} dual spec` : s.name;
}

/** The roles a need is for: its own, or for any spec of a class, every role the class's specs fill. */
export function needRoles(need: RecruitmentNeed): NonNullable<RecruitmentNeed['role']>[] {
  if (need.role) return [need.role];
  const cls = CLASSES.find((k) => k.name === need.className);
  const roles = new Set(specsOfClass(cls?.id ?? '').map((s) => s.role));
  return (['Tank', 'Healer', 'Melee', 'Ranged'] as const).filter((r) => roles.has(r.toLowerCase() as Spec['role']));
}

const GROUPS: readonly { id: GroupId; title: string; roles: readonly RecruitmentNeed['role'][] }[] = [
  { id: 'tank', title: 'Tanks', roles: ['Tank'] },
  { id: 'healer', title: 'Healers', roles: ['Healer'] },
  { id: 'damage', title: 'Damage', roles: ['Melee', 'Ranged'] }
];

/** Whether a need is for this night. The hub sends night ids ("wed"); the preview's samples use names. */
const forNight = (need: RecruitmentNeed, night: string) =>
  need.raidDays.some((d) => (raidNight(d)?.id ?? d) === night);

/** One night's needs as the homepage's three groups. */
export function nightGroups(needs: readonly RecruitmentNeed[], night: string): NeedGroup[] {
  const tonight = needs.filter((n) => forNight(n, night));
  return GROUPS.map(({ id, title, roles }) => {
    const classes: NeedGroup['classes'] = [];
    for (const n of tonight.filter((x) => needRoles(x).some((r) => roles.includes(r)))) {
      let c = classes.find((x) => x.name === n.className);
      if (!c) {
        const known = CLASSES.find((k) => k.name === n.className);
        c = { name: n.className, colour: known?.colour ?? 'currentColor', specs: [] };
        classes.push(c);
      }
      if (!c.specs.some((s) => s.name === n.spec)) {
        c.specs.push({ name: n.spec, priority: n.priority, ...(n.secondarySpec ? { dual: n.secondarySpec } : {}) });
      }
    }
    return { id, title, open: classes.length > 0, classes };
  });
}

const WANTED: Record<GroupId, string> = { tank: 'tanks', healer: 'healers', damage: 'damage dealers' };

/** The line under the night picker: who the night wants, or that it is full. */
export function nightSummary(groups: readonly NeedGroup[], nightName: string): string {
  const open = groups.filter((g) => g.open).map((g) => WANTED[g.id]);
  if (!open.length) return `${nightName} is full for now. Apply anyway and the officers will keep you in mind.`;
  const list = open.length < 2 ? open[0] : `${open.slice(0, -1).join(', ')} and ${open[open.length - 1]}`;
  return `${nightName} is recruiting ${list}.`;
}
