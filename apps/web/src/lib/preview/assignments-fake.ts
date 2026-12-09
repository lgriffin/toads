/**
 * The preview's assignment sheets: one sample sheet in the browser only, so a night's assignments work on GitHub Pages
 * with no hub behind it. Changes last until the page reloads.
 */
import { ApiError } from '$lib/api';
import { readExport, type AssignmentSheet, type AssignmentsBackend, type RosterEntry } from '$lib/assignments';
import { SPECS } from '$lib/comp';

const ROSTER: RosterEntry[] = [
  ['Rezz', 'warrior', 'warrior-protection', 'tank'],
  ['Blixpala', 'paladin', 'paladin-protection', 'tank'],
  ['Headrushd', 'druid', 'druid-guardian', 'tank'],
  ['Baedan', 'paladin', 'paladin-holy', 'healer'],
  ['Paileepriest', 'priest', 'priest-holy', 'healer'],
  ['Jambala', 'shaman', 'shaman-restoration', 'healer'],
  ['Osthia', 'priest', 'priest-discipline', 'healer'],
  ['Zulou', 'shaman', 'shaman-restoration', 'healer'],
  ['Furras', 'druid', 'druid-restoration', 'healer'],
  ['Retblast', 'paladin', 'paladin-retribution', 'melee'],
  ['Dagerin', 'rogue', 'rogue-combat', 'melee'],
  ['Hozx', 'rogue', 'rogue-combat', 'melee'],
  ['Covidweber', 'warrior', 'warrior-fury', 'melee'],
  ['Autisham', 'shaman', 'shaman-enhancement', 'melee'],
  ['Jetlock', 'warlock', 'warlock-destruction', 'ranged'],
  ['Ghislainex', 'warlock', 'warlock-affliction', 'ranged'],
  ['Wrac', 'warlock', 'warlock-destruction', 'ranged'],
  ['Pyfpaf', 'warlock', 'warlock-demonology', 'ranged'],
  ['Cocainho', 'mage', 'mage-fire', 'ranged'],
  ['Cptdenim', 'mage', 'mage-frost', 'ranged'],
  ['Poohwithagun', 'hunter', 'hunter-beast-mastery', 'ranged'],
  ['Imakandi', 'hunter', 'hunter-marksmanship', 'ranged'],
  ['Illidan', 'hunter', 'hunter-survival', 'ranged']
  // The last two have not confirmed yet, as a Raid-Helper sign-up still in flight shows.
].map(([name, wow_class, spec, role], i) => ({ name, wow_class, spec, role, confirmed: i < 21 }) as RosterEntry);

// Roughly as the hub reads it: a seat is confirmed unless it says otherwise or is tentative, late or queued.
const confirmedSeat = (s: { className?: string; isConfirmed?: boolean | string; status?: string }) =>
  s.isConfirmed !== undefined
    ? s.isConfirmed === true || String(s.isConfirmed).toLowerCase() === 'confirmed'
    : !['tentative', 'late'].includes((s.className ?? '').toLowerCase()) && (s.status ?? '').toLowerCase() !== 'queued';

const r = (who: string, to = '', marker = '') => ({ who, to, marker });

let nextId = 13;
const nights: Record<string, AssignmentSheet[]> = {
  wed: [
    {
      id: 12,
      raid_day: 'wed',
      title: 'Molten Core',
      shared: true,
      notes: 'Flasks on from Lucifron. Healers: call it in voice if a tank drops.',
      groups: {
        judgements: { rows: [r('Baedan', 'Wisdom'), r('Blixpala', 'Light'), r('Retblast', 'Crusader')], notes: '' },
        curses: { rows: [r('Jetlock', 'Elements'), r('Ghislainex', 'Recklessness'), r('Wrac', 'Shadow')], notes: '' },
        soulstones: { rows: [r('Jetlock', 'Rezz'), r('Ghislainex', 'Blixpala'), r('Wrac', 'Paileepriest')], notes: '' },
        misdirects: { rows: [r('Poohwithagun', '1st'), r('Imakandi', '2nd'), r('Illidan', '3rd')], notes: '' },
        kicks: {
          rows: [r('Dagerin', '', 'skull'), r('Covidweber', '', 'cross'), r('Hozx', '', 'square'), r('Cptdenim', '', 'moon')],
          notes: 'Kick the casters on your marker; backups call it in voice.'
        },
        backup_kicks: { rows: [r('Autisham', '', 'skull'), r('Cocainho', '', 'moon')], notes: '' },
        innervates: { rows: [r('Furras', 'Cocainho'), r('Headrushd', 'Cocainho')], notes: '' },
        tanks: { rows: [r('Rezz', 'Boss', 'skull'), r('Blixpala', 'Adds', 'cross'), r('Headrushd', 'Off-tank', 'square')], notes: '' },
        tank_healing: { rows: [r('Paileepriest', 'Rezz', 'skull'), r('Baedan', 'Rezz', 'skull'), r('Zulou', 'Blixpala', 'cross')], notes: '' },
        trash_healing: { rows: [r('Jambala', 'Rezz'), r('Osthia', 'Blixpala'), r('Zulou', 'Headrushd')], notes: '' },
        crowd_control: {
          rows: [r('Jetlock', 'Banish', 'triangle'), r('Ghislainex', 'Fear', 'diamond'), r('Cocainho', 'Sheep', 'moon'), r('Furras', 'Hibernate', 'circle')],
          notes: ''
        }
      },
      roster: ROSTER,
      roster_source: 'raid-helper',
      roster_imported_at: '2026-12-08T19:00:00Z',
      revision: 4,
      updated_by: 'Toadmaster',
      updated_at: '2026-12-08T19:30:00Z'
    }
  ]
};

function find(day: string, id: number): AssignmentSheet {
  const found = (nights[day] ?? []).find((s) => s.id === id);
  if (!found) throw new ApiError(404, 'No such assignment sheet on this night');
  return found;
}

function put(day: string, sheet: AssignmentSheet): AssignmentSheet {
  nights[day] = (nights[day] ?? []).map((s) => (s.id === sheet.id ? sheet : s));
  return sheet;
}

export const previewAssignments: AssignmentsBackend = {
  async sheets(day) {
    return { raid_day: day, can_edit: true, sheets: [...(nights[day] ??= [])] };
  },
  async create(day, title, copyOf) {
    const from = copyOf ? find(day, copyOf) : null;
    const sheet: AssignmentSheet = {
      id: nextId++,
      raid_day: day,
      title: title.trim(),
      shared: false,
      notes: from?.notes ?? '',
      groups: structuredClone(from?.groups ?? {}),
      roster: from?.roster ?? [],
      roster_source: from?.roster_source ?? '',
      roster_imported_at: from?.roster_imported_at ?? null,
      revision: 1,
      updated_by: 'You',
      updated_at: new Date().toISOString()
    };
    (nights[day] ??= []).unshift(sheet);
    return sheet;
  },
  async save(day, id, changes) {
    const old = find(day, id);
    if (old.revision !== changes.revision) throw new ApiError(409, 'Another officer saved this sheet after you opened it.');
    return put(day, { ...old, ...changes, revision: old.revision + 1, updated_by: 'You', updated_at: new Date().toISOString() });
  },
  async remove(day, id) {
    find(day, id);
    nights[day] = nights[day].filter((s) => s.id !== id);
  },
  async roster(day, id, raidHelperExport) {
    const old = find(day, id);
    const data = readExport(JSON.stringify(raidHelperExport));
    const raw = (data?.slots ?? data?.signUps) as
      | { name?: string; className?: string; specName?: string; isConfirmed?: boolean | string; status?: string }[]
      | undefined;
    if (!Array.isArray(raw)) throw new ApiError(422, 'That Raid-Helper export has no sign-ups in it');
    const roster = raw
      .filter((s) => s.name && s.className)
      .map((s) => {
        // Roughly as the hub reads it: "Protection1" is Protection; a class with no such spec is counted as ranged.
        const wow_class = s.className!.toLowerCase();
        const specName = (s.specName ?? '').replace(/\d+$/, '').toLowerCase();
        const spec = SPECS.find((x) => x.wowClass === wow_class && x.name.toLowerCase() === specName);
        return { name: s.name!, wow_class, spec: spec?.id ?? '', role: spec?.role ?? 'ranged', confirmed: confirmedSeat(s) } as RosterEntry;
      });
    const sheet = put(day, { ...old, roster, roster_source: 'raid-helper', roster_imported_at: new Date().toISOString() });
    return { sheet, skipped: [] };
  },
  imageUrl: () => null
};
