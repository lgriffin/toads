<script lang="ts">
  import { CLASSES, classOf, specOf } from '$lib/comp';
  import {
    PRIORITIES,
    choiceLabel,
    choicesLeft,
    dualSpecsFor,
    findChoice,
    needLabel,
    needsError,
    picksOf,
    type NeedPick,
    type NeedsBackend,
    type NightNeed,
    type NightNeeds
  } from '$lib/recruiting';
  import type { NeedPriority } from '$lib/community';

  // One raid night's recruitment needs: the specs its officers want, or a class for any of its specs, which the
  // homepage shows visitors who pick this night. A spec can be a dual-spec recruit, with a second spec of its class. A group with nothing listed reads "Full for now" there. The API checks that the viewer runs this
  // night (manage_recruitment for the day); this card only shows itself to them.
  let { backend, day, night }: { backend: NeedsBackend; day: string; night: string } = $props();

  let current = $state<NightNeeds | null>(null);
  let loadError = $state('');
  let typed = $state('');
  let priority = $state<NeedPriority>('medium');
  let dual = $state(false);
  let dualSpec = $state('');
  let busy = $state(false);
  let message = $state('');
  let failed = $state(false);

  const left = $derived(current ? choicesLeft(current.needs) : []);
  const match = $derived(findChoice(typed, left));
  // A dual-spec recruit needs a spec, not a whole class, to pair the second spec with.
  const dualChoices = $derived(match?.kind === 'spec' ? dualSpecsFor(match.id) : []);
  $effect(() => {
    if (!dualChoices.some((s) => s.id === dualSpec)) dualSpec = '';
  });

  $effect(() => {
    backend
      .needs(day)
      .then((n) => {
        current = n;
        loadError = '';
      })
      .catch((e) => (loadError = needsError(e)));
  });

  async function save(picks: NeedPick[], done: string, clear = false) {
    busy = true;
    try {
      current = await backend.save(day, picks);
      message = done;
      failed = false;
      if (clear) {
        typed = '';
        dual = false;
        dualSpec = '';
      }
    } catch (e) {
      message = needsError(e);
      failed = true;
    } finally {
      busy = false;
    }
  }

  function add(event: SubmitEvent) {
    event.preventDefault();
    if (!current) return;
    if (!match) {
      message = typed.trim()
        ? `No single spec or class matches “${typed.trim()}”; pick one from the list.`
        : 'Type or pick a spec or class.';
      failed = true;
      return;
    }
    if (dual && match.kind === 'class') {
      message = 'Pick a spec, not a whole class, for a dual-spec recruit.';
      failed = true;
      return;
    }
    if (dual && !dualSpec) {
      message = 'Pick the second spec for this dual-spec recruit.';
      failed = true;
      return;
    }
    const second = dual ? dualSpec : null;
    const said = second ? `${choiceLabel(match)}, dual spec ${specOf(second)?.name}` : choiceLabel(match);
    save(
      [...picksOf(current.needs), { spec_id: match.id, secondary_spec_id: second, priority }],
      `${night} is now recruiting ${said}.`,
      true
    );
  }

  const label = (specId: string) => {
    const n = current?.needs.find((x) => x.spec_id === specId);
    return n ? needLabel(n) : specId;
  };

  const colourOf = (n: NightNeed) =>
    classOf(specOf(n.spec_id)?.wowClass ?? n.spec_id)?.colour ??
    CLASSES.find((c) => c.name === n.class_name)?.colour ??
    'currentColor';

  function setDual(specId: string, to: string) {
    if (!current) return;
    const picks = picksOf(current.needs).map((p) => (p.spec_id === specId ? { ...p, secondary_spec_id: to || null } : p));
    const s = specOf(specId);
    const named = s ? `${s.name} ${classOf(s.wowClass)?.name ?? ''}`.trim() : specId;
    save(picks, to ? `${named} is now a dual-spec recruit with ${specOf(to)?.name}.` : `${named} is no longer a dual-spec recruit.`);
  }

  function setPriority(specId: string, to: NeedPriority) {
    if (!current) return;
    const picks = picksOf(current.needs).map((p) => (p.spec_id === specId ? { ...p, priority: to } : p));
    save(picks, `${label(specId)} is now ${to} priority.`);
  }

  function remove(specId: string) {
    if (!current) return;
    save(
      picksOf(current.needs).filter((p) => p.spec_id !== specId),
      `${label(specId)} is off the ${night} list.`
    );
  }
</script>

<section class="card needs" aria-labelledby="needs-{day}-h">
  <h2 id="needs-{day}-h">{night} recruitment needs</h2>
  {#if loadError}
    <p class="err" role="alert">{loadError}</p>
  {:else if !current}
    <p class="muted" role="status">Loading…</p>
  {:else}
    {#if current.needs.length}
      <ul class="list">
        {#each current.needs as n (n.spec_id)}
          {@const duals = dualSpecsFor(n.spec_id)}
          <li style="--c: {colourOf(n)}">
            <span class="who"><strong>{needLabel(n)}</strong> <span class="muted">{n.role ?? 'Any role'}</span></span>
            {#if duals.length}
              <label class="sr-only" for="needs-{day}-{n.spec_id}-d">Dual spec for {n.spec} {n.class_name}</label>
              <select
                id="needs-{day}-{n.spec_id}-d"
                value={n.secondary_spec_id ?? ''}
                disabled={busy}
                onchange={(e) => setDual(n.spec_id, e.currentTarget.value)}
              >
                <option value="">No dual spec</option>
                {#each duals as d (d.id)}<option value={d.id}>Dual spec {d.name}</option>{/each}
              </select>
            {/if}
            <label class="sr-only" for="needs-{day}-{n.spec_id}-p">Priority for {needLabel(n)}</label>
            <select
              id="needs-{day}-{n.spec_id}-p"
              value={n.priority}
              disabled={busy}
              onchange={(e) => setPriority(n.spec_id, e.currentTarget.value as NeedPriority)}
            >
              {#each PRIORITIES as p (p.id)}<option value={p.id}>{p.label}</option>{/each}
            </select>
            <button type="button" class="btn" disabled={busy} onclick={() => remove(n.spec_id)}>
              Remove<span class="sr-only"> {needLabel(n)} from {night}</span>
            </button>
          </li>
        {/each}
      </ul>
    {:else}
      <p class="muted">Nothing listed, so the homepage shows {night} as full for now.</p>
    {/if}

    <form class="add" onsubmit={add}>
      <div class="field">
        <label for="needs-{day}-q">Add a spec or class</label>
        <input
          id="needs-{day}-q"
          list="needs-{day}-specs"
          autocomplete="off"
          spellcheck="false"
          maxlength="40"
          placeholder="Type to search, such as resto shaman or mage"
          bind:value={typed}
          disabled={!left.length}
        />
        <datalist id="needs-{day}-specs">
          {#each left as c (c.id)}<option value={choiceLabel(c)}></option>{/each}
        </datalist>
      </div>
      <div class="field prio">
        <label for="needs-{day}-prio">Priority</label>
        <select id="needs-{day}-prio" bind:value={priority}>
          {#each PRIORITIES as p (p.id)}<option value={p.id}>{p.label}</option>{/each}
        </select>
      </div>
      <button class="btn primary" type="submit" disabled={busy || !left.length || !typed.trim()}>Add</button>
      <div class="dual">
        <label class="toggle">
          <input type="checkbox" bind:checked={dual} disabled={match?.kind === 'class'} />
          Dual-spec recruit
        </label>
        {#if dual}
          <label class="sr-only" for="needs-{day}-dual">Second spec</label>
          <select id="needs-{day}-dual" bind:value={dualSpec} disabled={!dualChoices.length}>
            <option value="">{dualChoices.length ? 'Second spec…' : 'Pick a spec first'}</option>
            {#each dualChoices as d (d.id)}<option value={d.id}>{d.name}</option>{/each}
          </select>
        {/if}
      </div>
    </form>
    <p class="muted small">
      Name a class, such as Mage, when any of its specs will do. Tick dual-spec recruit to name a primary spec and the
      second spec you want them to play too. Tanks, healers or damage with nothing listed show as “Full for now” to
      visitors who pick {night}.
    </p>
    {#if message}<p class={failed ? 'err' : 'ok'} role="status">{message}</p>{/if}
  {/if}
</section>

<style>
  .needs { display: grid; gap: 0.75rem; align-content: start; }
  .needs h2, .needs p { margin: 0; }
  .list { list-style: none; margin: 0; padding: 0; display: grid; }
  .list li {
    display: flex; flex-wrap: wrap; align-items: center; gap: 0.5rem 0.75rem; padding: 0.4rem 0 0.4rem 0.6rem;
    border-bottom: 1px solid var(--line); border-left: 3px solid var(--c);
  }
  .who { flex: 1 1 10rem; min-width: 0; overflow-wrap: anywhere; }
  .add { display: flex; flex-wrap: wrap; gap: 0.5rem 0.75rem; align-items: flex-end; }
  .add .field { flex: 1 1 14rem; }
  .add .prio { flex: 0 1 8rem; }
  .dual { flex: 1 1 100%; display: flex; flex-wrap: wrap; gap: 0.5rem 0.75rem; align-items: center; }
  .toggle { display: inline-flex; gap: 0.4rem; align-items: center; }
  .small { font-size: 0.85rem; }
</style>
