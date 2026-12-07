import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  EMPTY_APPLICATION,
  RECRUIT_DRAFT_KEY,
  forgetRecruitDraft,
  nightsList,
  rolesForClass,
  roomState,
  specsForClass,
  toApiBody,
  validateApplication,
  type ApplicationInput
} from './application';

const good: ApplicationInput = {
  characterName: 'Bogwalker',
  className: 'Shaman',
  primaryRole: 'Melee',
  secondaryRole: 'Healer',
  whyToads: 'A friend raids Sundays with you and says it is the friendliest pond on the server.',
  raidDay: 'sun'
};

const errors = (over: Partial<ApplicationInput>) => validateApplication({ ...good, ...over });

describe('validateApplication', () => {
  it('accepts a complete application', () => {
    expect(validateApplication(good)).toEqual({});
  });
  it('treats the secondary role as optional', () => {
    expect(errors({ secondaryRole: '' })).toEqual({});
  });
  it('requires name, class, primary role and why Toads', () => {
    expect(Object.keys(validateApplication(EMPTY_APPLICATION)).sort()).toEqual(
      ['characterName', 'className', 'primaryRole', 'whyToads'].sort()
    );
  });

  it('asks for one of the nights on offer', () => {
    const nights = ['wed', 'sun'];
    expect(validateApplication(good, nights)).toEqual({});
    expect(validateApplication({ ...good, raidDay: '' }, nights).raidDay).toBe('Pick the night you want to raid.');
    expect(validateApplication({ ...good, raidDay: 'fri' }, nights).raidDay).toBeDefined();
    // An older hub offers no nights, so there is nothing to pick.
    expect(validateApplication({ ...good, raidDay: '' })).toEqual({});
  });

  it.each([
    'Hopscotch',
    'Jo',
    'Twelveletter',
    'Frögé',
    'Ëlùne',
    '  Tadpole  ',
    'Frög',
    'Big Toad',
    'Lily Pad Hopper',
    'Big   Toad',
    'Ëlùne Pond',
    'Twentyfourletters Toadyy'
  ])('accepts name %j', (n) => {
    expect(errors({ characterName: n }).characterName).toBeUndefined();
  });
  it.each([
    'X',
    'Twentyfiveletters Toadyyy',
    'Frog1',
    'Frog Walker2',
    'Frog\tWalker',
    'Frog\u00a0Walker',
    'Frog-walker',
    "Frog'); DROP TABLE",
    '<script>',
    'Frog​gy',
    'Frog‮gy',
    'Frog\ngy',
    '𝐅𝐫𝐨𝐠'.repeat(7),
    '١٢٣٤'
  ])('rejects name %j', (n) => {
    expect(errors({ characterName: n }).characterName).toBeDefined();
  });

  it('rejects classes and roles not in the lists', () => {
    expect(errors({ className: 'Death Knight' }).className).toBeDefined();
    expect(errors({ className: '__proto__' }).className).toBeDefined();
    expect(errors({ className: 'constructor' }).className).toBeDefined();
    expect(errors({ primaryRole: 'DPS' }).primaryRole).toBeDefined();
    expect(errors({ secondaryRole: 'toString' }).secondaryRole).toBeDefined();
  });
  it('rejects a role the class cannot fill', () => {
    expect(errors({ className: 'Mage', primaryRole: 'Tank', secondaryRole: '' }).primaryRole).toBe('Mages raid as Ranged.');
    expect(errors({ className: 'Rogue', primaryRole: 'Melee', secondaryRole: 'Healer' }).secondaryRole).toBe(
      'Rogues raid as Melee.'
    );
    expect(errors({ className: 'Paladin', primaryRole: 'Ranged' }).primaryRole).toBe(
      'Paladins raid as Tank, Healer or Melee.'
    );
    expect(errors({ className: 'Druid', primaryRole: 'Tank', secondaryRole: 'Healer' })).toEqual({});
  });
  it('wants two different roles', () => {
    expect(errors({ secondaryRole: 'Melee' }).secondaryRole).toMatch(/different role/);
  });
  it('limits why Toads', () => {
    expect(errors({ whyToads: '   ' }).whyToads).toBeDefined();
    expect(errors({ whyToads: 'x'.repeat(1000) }).whyToads).toBeUndefined();
    expect(errors({ whyToads: 'x'.repeat(1001) }).whyToads).toBeDefined();
  });
});

describe('rolesForClass', () => {
  it('lists the roles any spec of the class fills, in role order', () => {
    expect(rolesForClass('Druid')).toEqual(['Tank', 'Healer', 'Melee', 'Ranged']);
    expect(rolesForClass('Paladin')).toEqual(['Tank', 'Healer', 'Melee']);
    expect(rolesForClass('Hunter')).toEqual(['Ranged']);
    expect(rolesForClass('__proto__')).toEqual([]);
  });
});

describe('nightsList', () => {
  it('names the nights on offer', () => {
    const night = (name: string) => ({ id: name.slice(0, 3).toLowerCase(), name });
    expect(nightsList([night('Wednesday'), night('Thursday'), night('Sunday')])).toBe('Wednesday, Thursday and Sunday');
    expect(nightsList([night('Sunday')])).toBe('Sunday');
  });
});

describe('toApiBody', () => {
  it('sends a two-word name trimmed and single spaced', () => {
    expect(toApiBody({ ...good, characterName: '  Big    Toad ' }).character_name).toBe('Big Toad');
  });

  it('sends the API’s field names, trimmed, with no secondary role as null', () => {
    expect(toApiBody({ ...good, characterName: '  Bogwalker ', secondaryRole: '', whyToads: ' Friends. ' })).toEqual({
      character_name: 'Bogwalker',
      class_name: 'Shaman',
      role: 'Melee',
      secondary_role: null,
      spec: '',
      secondary_spec: '',
      why_toads: 'Friends.',
      raid_days: ['sun']
    });
    expect(toApiBody({ ...good, raidDay: '' }).raid_days).toEqual([]);
  });

  it('sends a primary spec and a dual spec, and no dual spec without a primary', () => {
    const body = toApiBody({ ...good, primarySpec: 'Restoration', secondarySpec: 'Elemental' });
    expect([body.spec, body.secondary_spec]).toEqual(['Restoration', 'Elemental']);
    expect(toApiBody({ ...good, primarySpec: '', secondarySpec: 'Elemental' }).secondary_spec).toBe('');
  });
});

describe('specs on the recruit form', () => {
  it('offers the hub catalogue’s specs of the class, Guardian apart from Feral', () => {
    expect(specsForClass('Druid')).toEqual(['Balance', 'Feral', 'Guardian', 'Restoration']);
    expect(specsForClass('Nope')).toEqual([]);
  });

  it('takes no specs, or specs of the class with a dual spec that differs from the primary', () => {
    expect(validateApplication({ ...good, primarySpec: 'Restoration', secondarySpec: 'Enhancement' })).toEqual({});
    expect(validateApplication({ ...good, primarySpec: 'Fire' }).primarySpec).toMatch(/spec of your class/);
    expect(validateApplication({ ...good, secondarySpec: 'Elemental' }).secondarySpec).toMatch(/primary spec first/);
    expect(
      validateApplication({ ...good, primarySpec: 'Elemental', secondarySpec: 'Elemental' }).secondarySpec
    ).toMatch(/different spec/);
    expect(validateApplication({ ...good, primarySpec: 'Elemental', secondarySpec: 'Frost' }).secondarySpec).toMatch(
      /spec of your class/
    );
  });
});

describe('forgetRecruitDraft', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('drops the saved answers and nothing else', () => {
    const store = new Map([
      [RECRUIT_DRAFT_KEY, '{"characterName":"Bogwalker"}'],
      ['other', 'kept']
    ]);
    vi.stubGlobal('sessionStorage', { removeItem: (k: string) => store.delete(k) });
    forgetRecruitDraft();
    expect([...store.keys()]).toEqual(['other']);
  });
  it('shrugs off blocked storage', () => {
    vi.stubGlobal('sessionStorage', {
      removeItem: () => {
        throw new Error('blocked');
      }
    });
    expect(() => forgetRecruitDraft()).not.toThrow();
  });
});

describe('roomState', () => {
  it('links only to a room the Toad Bot has opened', () => {
    const url = 'https://discord.com/channels/1/2';
    expect(roomState([{ id: 3, interview_room_url: url }], 3)).toEqual({ kind: 'ready', url });
    expect(roomState([{ id: 3, interview_room_url: null }], 3)).toEqual({ kind: 'opening' });
    expect(roomState([{ id: 4, interview_room_url: url }], 3)).toEqual({ kind: 'opening' });
  });
  it('says why a room could not open', () => {
    const reason = 'The Toad Bot needs Manage Roles in the server';
    expect(roomState([{ id: 3, interview_room_error: reason }], 3)).toEqual({ kind: 'failed', reason });
  });
});
