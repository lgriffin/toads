/**
 * The preview's absences: sample data in the browser only, so the Calendar and the Raid page work on GitHub Pages with
 * no hub behind them. Dates are counted from today so the sample never goes stale; changes last until a reload.
 */
import { ApiError, type Session } from '$lib/api';
import {
  isoDate,
  weekdayOf,
  type Absence,
  type AbsenceIn,
  type AbsencesBackend,
  type SignOff,
  type SignOffPlan,
  type TeamAbsences
} from '$lib/absences';
import type { PreviewRole } from './gate';
import { NAMES as ROSTER_NAMES } from './comp-fake';
import { NIGHT_IDS, NIGHT_NAMES } from '$lib/nights';

export const PREVIEW_DAY_NAMES: Record<string, string> = { ...NIGHT_NAMES };

/** The preview's raid days per view: Hopscotch raids Wednesday, leads it as an officer, or sees both as a super admin. */
export function previewRaidSession(role: PreviewRole | null): Pick<Session, 'raid_days' | 'officer_days' | 'day_names'> | null {
  if (role === null) return null;
  const officer_days = role === 'admin' ? [...NIGHT_IDS] : role === 'officer' ? ['wed'] : [];
  return { raid_days: ['wed'], officer_days, day_names: PREVIEW_DAY_NAMES };
}

const ME = 1;

/** The `n`th night from today of a raid day (0 is the next one). */
function night(day: string, n: number): string {
  const weekday = weekdayOf(PREVIEW_DAY_NAMES[day]) ?? 0;
  const d = new Date();
  d.setDate(d.getDate() + ((weekday - d.getDay() + 7) % 7) + 7 * n);
  return isoDate(d);
}

function nightsOf(day: string, first: string, last: string): string[] {
  const out: string[] = [];
  for (let n = 0; n < 60; n++) {
    const d = night(day, n);
    if (d > last) break;
    if (d >= first) out.push(d);
  }
  return out;
}

const SEED: [number, string, string, number, number, string | null][] = [
  [ME, 'Hopscotch', 'wed', 2, 2, 'Family wedding.'],
  [2, 'Lilypadd', 'wed', 0, 0, 'Working late.'],
  [3, 'Ribbit', 'wed', 1, 3, 'Half-term holiday.'],
  [4, 'Croak', 'sun', 0, 1, 'Visiting family.'],
  [5, 'Bogwort', 'sun', 3, 3, 'Moving house.']
];

let rows: Absence[] = SEED.map(([member_id, member_name, raid_day, from, to, note], i) => {
  const first_date = night(raid_day, from);
  const last_date = night(raid_day, to);
  return { id: i + 1, member_id, member_name, raid_day, first_date, last_date, note, nights: nightsOf(raid_day, first_date, last_date) };
});

/** The same rules as the API, so the preview refuses what the hub would. */
function check(day: string, body: AbsenceIn, editing?: Absence): Pick<Absence, 'first_date' | 'last_date' | 'note' | 'nights'> {
  const today = isoDate(new Date());
  const first_date = body.first_date;
  const last_date = body.last_date || first_date;
  if (last_date < first_date) throw new ApiError(422, 'The last day comes before the first');
  // One already under way keeps its first day.
  if ((first_date < today && first_date !== editing?.first_date) || last_date < today) throw new ApiError(422, 'Pick a date from today on');
  const nights = nightsOf(day, first_date < today ? today : first_date, last_date);
  if (!nights.length) throw new ApiError(422, 'Those dates hold no raid night for this team');
  const note = body.note?.trim() ?? '';
  if (!note) throw new ApiError(422, 'Add a note so the officers know why');
  const clash = (r: Absence) => r.member_id === ME && r.raid_day === day && r.id !== editing?.id && r.first_date <= last_date && first_date <= r.last_date;
  if (rows.some(clash)) throw new ApiError(409, 'There is already an absence on those dates; change that one instead');
  return { first_date, last_date, note, nights };
}

/** The preview's Raid-Helper event: the day's next night, where Ribbit had signed up as a tank. */
const RAID_HELPER_SIGNUPS: Record<string, string> = { Ribbit: 'Tank' };
const signedOff = new Set<string>();

function raidHelperPlan(day: string, event: string, sending: boolean): SignOffPlan {
  const id = event.match(/\d{17,20}/g)?.at(-1);
  if (!id) throw new ApiError(422, "Paste the Raid-Helper event's link or id");
  const date = night(day, 0);
  const away = rows.filter((r) => r.raid_day === day && r.first_date <= date && date <= r.last_date);
  const sign_offs: SignOff[] = away
    .map((a): SignOff => {
      const key = `${id}:${a.member_id}`;
      const current = signedOff.has(key) ? 'Absence' : (RAID_HELPER_SIGNUPS[a.member_name] ?? '');
      const action = current === 'Absence' ? 'already' : current ? 'signed_up' : 'add';
      if (sending && action === 'add') signedOff.add(key);
      const outcome = action !== 'add' ? 'unchanged' : sending ? 'sent' : 'planned';
      return { member_id: a.member_id, member_name: a.member_name, action, current_class: current, outcome, reason: '' };
    })
    .sort((x, y) => x.member_name.localeCompare(y.member_name));
  return { event_id: id, title: 'Karazhan', night: date, sign_offs };
}

const soonest = (a: Absence, b: Absence) => a.first_date.localeCompare(b.first_date) || a.id - b.id;

export const previewAbsences: AbsencesBackend = {
  async mine() {
    return rows.filter((r) => r.member_id === ME).sort(soonest);
  },
  async report(day: string, body: AbsenceIn) {
    const checked = check(day, body);
    const row: Absence = { id: Math.max(0, ...rows.map((r) => r.id)) + 1, member_id: ME, member_name: 'Hopscotch', raid_day: day, ...checked };
    rows = [...rows, row];
    return row;
  },
  async change(day: string, id: number, body: AbsenceIn) {
    const held = rows.find((r) => r.id === id && r.member_id === ME && r.raid_day === day && r.last_date >= isoDate(new Date()));
    if (!held) throw new ApiError(404, 'No such absence');
    const row: Absence = { ...held, ...check(day, body, held) };
    rows = rows.map((r) => (r.id === id ? row : r));
    return row;
  },
  async cancel(id: number) {
    if (!rows.some((r) => r.id === id && r.member_id === ME)) throw new ApiError(404, 'No such absence');
    rows = rows.filter((r) => r.id !== id);
  },
  async team(day: string): Promise<TeamAbsences> {
    const absences = rows.filter((r) => r.raid_day === day).sort(soonest);
    const nights = Array.from({ length: 8 }, (_, n) => night(day, n)).map((date) => ({
      date,
      absent: absences.filter((a) => a.first_date <= date && date <= a.last_date)
    }));
    return { raid_day: day, nights, absences };
  },
  async reportFor(day: string, memberId: number, body: AbsenceIn) {
    const first_date = body.first_date;
    const last_date = body.last_date || first_date;
    const note = body.note?.trim() ?? '';
    if (!note) throw new ApiError(422, 'Add a note so the officers know why');
    const nights = nightsOf(day, first_date, last_date);
    if (!nights.length) throw new ApiError(422, 'Those dates hold no raid night for this team');
    const known = rows.find((r) => r.member_id === memberId);
    const row: Absence = {
      id: Math.max(0, ...rows.map((r) => r.id)) + 1,
      member_id: memberId,
      member_name: ROSTER_NAMES.get(memberId) ?? known?.member_name ?? 'A raider',
      raid_day: day,
      first_date,
      last_date,
      note,
      nights,
      added_by_name: 'Hopscotch'
    };
    rows = [...rows, row];
    return row;
  },
  async raidHelperConnected() {
    return true;
  },
  async raidHelperPlan(day: string, event: string) {
    return raidHelperPlan(day, event, false);
  },
  async raidHelperSend(day: string, event: string) {
    return raidHelperPlan(day, event, true);
  }
};
