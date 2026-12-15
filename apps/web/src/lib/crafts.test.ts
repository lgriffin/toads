import { describe, expect, it } from 'vitest';
import { ApiError } from './api';
import { CRAFTING_PROFESSIONS, GATHERING, craftsError, fold, hubCrafts, matches } from './crafts';
import { previewCraftsBackend } from './preview/crafts-fake';

describe('find a crafter', () => {
  it('matches every word of a search, as the hub does', () => {
    expect(fold('  Flask  of the  TITANS ')).toBe('flask of the titans');
    expect(matches('Flask of the Titans', 'titans flask')).toBe(true);
    expect(matches('Flask of the Titans', 'titans helm')).toBe(false);
    expect(matches('Lionheart Helm', 'LION')).toBe(true);
  });

  it('offers only professions that make things', () => {
    const ids = CRAFTING_PROFESSIONS.map((p) => p.id);
    for (const g of GATHERING) expect(ids).not.toContain(g);
    expect(ids).toContain('alchemy');
    expect(ids).toContain('cooking');
  });

  it('calls the hub routes', async () => {
    const calls: [string, RequestInit | undefined][] = [];
    const f = (async (path: string, init?: RequestInit) => {
      calls.push([path, init]);
      return new Response(init?.method === 'DELETE' ? null : '[]', { status: init?.method === 'DELETE' ? 204 : 200 });
    }) as typeof fetch;
    const hub = hubCrafts(f);
    await hub.mine();
    await hub.search('flask of');
    await hub.put(13510, 'alchemy', 'Bring the mats');
    await hub.find(' titans ', 'alchemy');
    await hub.find('', '');
    expect(calls.map(([p]) => p)).toEqual([
      '/api/me/crafts',
      '/api/crafts/items?q=flask%20of',
      '/api/me/crafts/13510',
      '/api/crafters?q=titans&profession=alchemy',
      '/api/crafters'
    ]);
    expect(JSON.parse(String(calls[2][1]?.body))).toEqual({ profession: 'alchemy', note: 'Bring the mats' });
  });

  it('says what went wrong', () => {
    expect(craftsError(new ApiError(401, ''))).toMatch(/Sign in/);
    expect(craftsError(new ApiError(422, 'Keep the note to 200 characters'))).toBe('Keep the note to 200 characters');
    expect(craftsError(new Error('boom'))).toMatch(/try again/);
  });
});

describe('the preview fake', () => {
  it('lists, finds and removes the visitor’s crafts', async () => {
    const fake = previewCraftsBackend();
    const titans = (await fake.find('titans', ''))[0];
    expect(titans.item.name).toBe('Flask of the Titans');
    expect(titans.crafters[0].member_name).toBe('Hopscotch');
    const [helm] = await fake.search('lionheart');
    await fake.put(helm.id, 'blacksmithing', '');
    expect((await fake.mine()).map((c) => c.item.name)).toContain('Lionheart Helm');
    expect((await fake.find('lionheart', '')).flatMap((f) => f.crafters.map((c) => c.member_name))).toEqual([
      'Ribbit',
      'Hopscotch'
    ]);
    await fake.remove(helm.id);
    await expect(fake.remove(helm.id)).rejects.toThrow();
    expect((await fake.find('', 'engineering')).map((f) => f.item.name)).toEqual([
      'Core Marksman Rifle',
      'Goblin Rocket Helmet'
    ]);
  });
});
