import { describe, expect, it } from 'vitest';
import { ApiError } from './api';
import {
  GROUPS,
  ROWS_LIMIT,
  assignmentsError,
  colourOf,
  editableGroups,
  fillFromRoster,
  filledGroups,
  hubAssignments,
  readExport,
  sectionGroups,
  type RosterEntry
} from './assignments';
import { previewAssignments } from './preview/assignments-fake';

const ROSTER: RosterEntry[] = [
  { name: 'Rezz', wow_class: 'warrior', spec: 'warrior-protection', role: 'tank', confirmed: true },
  { name: 'Baedan', wow_class: 'paladin', spec: 'paladin-holy', role: 'healer', confirmed: true },
  { name: 'Blixpala', wow_class: 'paladin', spec: 'paladin-protection', role: 'tank', confirmed: true },
  { name: 'Dagerin', wow_class: 'rogue', spec: 'rogue-combat', role: 'melee', confirmed: true }
];
const spec = (id: string) => GROUPS.find((g) => g.id === id)!;

describe('assignments', () => {
  it('colours a roster name in its class colour, whatever its case', () => {
    expect(colourOf(ROSTER, ' rezz ')).toBe('#c79c6e');
    expect(colourOf(ROSTER, 'Nobody')).toBeNull();
    expect(colourOf(ROSTER, '')).toBeNull();
  });

  it('fills a group from the roster by class or role, once each, keeping lines already typed', () => {
    const judgements = fillFromRoster(spec('judgements'), ROSTER, [{ who: 'Baedan', to: 'Wisdom', marker: '' }, { who: '', to: '', marker: '' }]);
    expect(judgements).toEqual([
      { who: 'Baedan', to: 'Wisdom', marker: '' },
      { who: 'Blixpala', to: '', marker: '' }
    ]);
    expect(fillFromRoster(spec('tanks'), ROSTER, []).map((r) => r.who)).toEqual(['Rezz', 'Blixpala']);
    const many = Array.from({ length: ROWS_LIMIT }, (_, i) => ({ who: `P${i}`, to: '', marker: '' }));
    expect(fillFromRoster(spec('kicks'), ROSTER, many)).toHaveLength(ROWS_LIMIT);
  });

  it('edits every group and sends only the filled ones, trimmed', () => {
    const groups = editableGroups({ groups: { kicks: { rows: [{ who: 'Dagerin', to: '', marker: 'skull' }], notes: 'n' } } });
    expect(Object.keys(groups)).toEqual(GROUPS.map((g) => g.id));
    groups.curses.rows.push({ who: '  ', to: '', marker: '' });
    groups.judgements.rows.push({ who: ' Baedan ', to: ' Wisdom ', marker: 'star' });
    groups.innervates.notes = '  Save it for the boss ';
    expect(filledGroups(groups)).toEqual({
      judgements: { rows: [{ who: 'Baedan', to: 'Wisdom', marker: '' }], notes: '' },
      kicks: { rows: [{ who: 'Dagerin', to: '', marker: 'skull' }], notes: 'n' },
      innervates: { rows: [], notes: 'Save it for the boss' }
    });
  });

  it('lists a section’s groups in catalogue order', () => {
    const sheet = { groups: { innervates: { rows: [], notes: 'x' }, judgements: { rows: [], notes: 'y' } } };
    expect(sectionGroups(sheet, 'raid').map((g) => g.spec.id)).toEqual(['judgements', 'innervates']);
    expect(sectionGroups(sheet, 'trash')).toEqual([]);
  });

  it('reads an export only when it is a JSON object', () => {
    expect(readExport('﻿{"slots": []}')).toEqual({ slots: [] });
    expect(readExport('[1]')).toBeNull();
    expect(readExport('nope')).toBeNull();
  });

  it('explains failures', () => {
    expect(assignmentsError(new ApiError(403, 'Forbidden'))).toMatch(/officers/);
    expect(assignmentsError(new ApiError(401, ''))).toMatch(/Sign in/);
    expect(assignmentsError(new ApiError(409, 'Reload to see'))).toBe('Reload to see');
    expect(assignmentsError(new Error('x'))).toMatch(/try again/);
  });

  it('calls the hub under the night’s path', async () => {
    const calls: [string, RequestInit | undefined][] = [];
    const f = (async (path: string, init?: RequestInit) => {
      calls.push([path, init]);
      return new Response(init?.method === 'DELETE' ? null : '{}', { status: init?.method === 'DELETE' ? 204 : 200 });
    }) as typeof fetch;
    const hub = hubAssignments(f);
    await hub.sheets('wed');
    await hub.create('wed', 'Molten Core', 3);
    await hub.create('wed', 'Onyxia');
    await hub.save('wed', 3, { revision: 1, title: 't', shared: true, notes: '', groups: {} });
    await hub.roster('wed', 3, { slots: [] });
    await hub.remove('wed', 3);
    expect(calls.map(([p, i]) => `${i?.method ?? 'GET'} ${p}`)).toEqual([
      'GET /api/days/wed/assignments',
      'POST /api/days/wed/assignments',
      'POST /api/days/wed/assignments',
      'PUT /api/days/wed/assignments/3',
      'POST /api/days/wed/assignments/3/roster',
      'DELETE /api/days/wed/assignments/3'
    ]);
    expect(JSON.parse(String(calls[1][1]?.body))).toEqual({ title: 'Molten Core', copy_of: 3 });
    expect(hub.imageUrl('wed', 3)).toBe('/api/days/wed/assignments/3/image.png');
  });

  it('works in the preview without a hub', async () => {
    const night = await previewAssignments.sheets('wed');
    const first = night.sheets[0];
    const copy = await previewAssignments.create('wed', 'Copy', first.id);
    expect(copy.groups).toEqual(first.groups);
    const saved = await previewAssignments.save('wed', copy.id, { revision: 1, title: 'Copy', shared: true, notes: '', groups: {} });
    expect(saved.revision).toBe(2);
    await expect(previewAssignments.save('wed', copy.id, { revision: 1, title: 'x', shared: false, notes: '', groups: {} })).rejects.toThrow();
    const loaded = await previewAssignments.roster('wed', copy.id, { slots: [{ name: 'Rezz', className: 'Warrior' }] });
    expect(loaded.sheet.roster.map((e) => e.name)).toEqual(['Rezz']);
    await expect(previewAssignments.roster('wed', copy.id, {})).rejects.toThrow();
    await previewAssignments.remove('wed', copy.id);
    await expect(previewAssignments.remove('wed', copy.id)).rejects.toThrow();
    expect(previewAssignments.imageUrl('wed', 1)).toBeNull();
    expect((await previewAssignments.sheets('thu')).sheets).toEqual([]);
  });
});
