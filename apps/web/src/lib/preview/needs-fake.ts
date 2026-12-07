/**
 * The preview's recruitment needs: the sample needs, kept in the browser only, so Officers > Recruitment and the
 * homepage work on GitHub Pages with no hub behind them. An officer's change shows on the homepage until the page
 * reloads.
 */
import { ApiError } from '$lib/api';
import { CLASSES, SPECS } from '$lib/comp';
import type { RecruitmentNeed } from '$lib/community';
import { needs as samples } from '$lib/mock/community';
import type { RaidDay } from '$lib/mock/data';
import { NIGHT_NAMES, raidNight } from '$lib/nights';
import type { NeedsBackend, NightNeed, NightNeeds } from '$lib/recruiting';

const ROLE: Record<string, NightNeed['role']> = { tank: 'Tank', healer: 'Healer', melee: 'Melee', ranged: 'Ranged' };

let store: RecruitmentNeed[] = samples.map((n) => ({ ...n, raidDays: [...n.raidDays] }));

const onNight = (n: RecruitmentNeed, day: string) => n.raidDays.length === 1 && raidNight(n.raidDays[0])?.id === day;

const specNamed = (className: string, name: string | null | undefined) =>
  SPECS.find((s) => s.name === name && CLASSES.find((c) => c.id === s.wowClass)?.name === className);

/** The class's one role, or null when its specs fill several. */
function classRole(classId: string): NightNeed['role'] {
  const roles = new Set(SPECS.filter((s) => s.wowClass === classId).map((s) => s.role));
  return roles.size === 1 ? ROLE[[...roles][0]] : null;
}

function view(day: string): NightNeeds {
  const needs: NightNeed[] = [];
  for (const n of store.filter((x) => onNight(x, day))) {
    const second = specNamed(n.className, n.secondarySpec);
    const id = n.spec ? specNamed(n.className, n.spec)?.id : CLASSES.find((c) => c.name === n.className)?.id;
    if (id) {
      needs.push({
        spec_id: id,
        class_name: n.className,
        spec: n.spec,
        role: n.role,
        priority: n.priority,
        secondary_spec_id: second?.id ?? null,
        secondary_spec: second?.name ?? null
      });
    }
  }
  return { raid_day: day, needs };
}

/** Every night's needs, as the homepage reads them. */
export const previewPublicNeeds = (): RecruitmentNeed[] => store.map((n) => ({ ...n, raidDays: [...n.raidDays] }));

export function previewNeeds(): NeedsBackend {
  return {
    needs: async (day) => view(day),
    save: async (day, picks) => {
      if (new Set(picks.map((p) => p.spec_id)).size !== picks.length) {
        throw new ApiError(422, 'A spec or class is listed twice');
      }
      const night = (NIGHT_NAMES[day] ?? day) as RaidDay;
      const fresh = picks.map((p): RecruitmentNeed => {
        const cls = CLASSES.find((c) => c.id === p.spec_id);
        if (cls) {
          if (p.secondary_spec_id) throw new ApiError(422, 'A dual-spec recruit needs a primary spec, not just a class');
          return { className: cls.name, spec: '', role: classRole(cls.id), priority: p.priority, raidDays: [night] };
        }
        const spec = SPECS.find((s) => s.id === p.spec_id);
        if (!spec) throw new ApiError(422, `No spec or class has the id ${p.spec_id}`);
        const second = p.secondary_spec_id ? SPECS.find((s) => s.id === p.secondary_spec_id) : undefined;
        if (p.secondary_spec_id && (!second || second.wowClass !== spec.wowClass || second.id === spec.id)) {
          throw new ApiError(422, 'A dual spec’s second spec must be another spec of the same class');
        }
        const className = CLASSES.find((c) => c.id === spec.wowClass)?.name ?? spec.wowClass;
        return {
          className,
          spec: spec.name,
          role: ROLE[spec.role],
          priority: p.priority,
          raidDays: [night],
          secondarySpec: second?.name ?? null
        };
      });
      store = [...store.filter((n) => !onNight(n, day)), ...fresh];
      return view(day);
    }
  };
}
