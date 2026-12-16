<script lang="ts">
  import { base } from '$app/paths';
  import { onMount } from 'svelte';
  import {
    CRAFTING_PROFESSIONS,
    MAX_CRAFTS,
    MIN_QUERY,
    NOTE_LIMIT,
    craftsError,
    type CraftsBackend,
    type MyCraft
  } from '$lib/crafts';
  import { itemFacts, qualityName, wowheadItem, type CatalogueItem } from '$lib/loot';

  // The high end items a member says they can craft (docs/crafters.md), under Your professions on Me. They find each one in the item catalogue, and can say
  // which profession makes it and add a note; every member then finds them on Crafter Corner.
  let { backend }: { backend: CraftsBackend } = $props();

  let crafts = $state<MyCraft[]>([]);
  let loaded = $state(false);
  let loadError = $state('');
  let busy = $state(false);
  let message = $state('');
  let failed = $state(false);
  // Per listed item, the profession and note as being edited.
  let drafts = $state<Record<number, { profession: string; note: string }>>({});

  let query = $state('');
  let results = $state<CatalogueItem[]>([]);
  let searching = $state(false);
  let searched = $state('');

  const listed = $derived(new Set(crafts.map((c) => c.item.id)));
  const full = $derived(crafts.length >= MAX_CRAFTS);

  /** Shows the list. Unsaved edits on other rows are kept; `fresh` names the item whose draft takes the saved values. */
  function show(list: MyCraft[], fresh: number | null = null) {
    crafts = [...list].sort((a, b) => a.item.name.localeCompare(b.item.name));
    drafts = Object.fromEntries(
      crafts.map((c) => [
        c.item.id,
        c.item.id !== fresh && drafts[c.item.id] ? drafts[c.item.id] : { profession: c.profession ?? '', note: c.note ?? '' }
      ])
    );
  }

  function changed(c: MyCraft): boolean {
    const d = drafts[c.item.id];
    return !!d && (d.profession !== (c.profession ?? '') || d.note.trim() !== (c.note ?? ''));
  }

  async function load() {
    try {
      show(await backend.mine());
      loadError = '';
    } catch (e) {
      loadError = craftsError(e);
    } finally {
      loaded = true;
    }
  }
  onMount(load);

  let timer: ReturnType<typeof setTimeout> | undefined;
  let searches = 0;
  function typed() {
    clearTimeout(timer);
    const ticket = ++searches;
    const q = query.trim();
    results = [];
    searched = '';
    searching = false;
    if (q.length >= MIN_QUERY) timer = setTimeout(() => search(q, ticket), 250);
  }
  async function search(q: string, ticket: number) {
    searching = true;
    try {
      const found = await backend.search(q);
      if (ticket !== searches) return;
      results = found;
      searched = q;
    } catch (e) {
      if (ticket === searches) say(craftsError(e), true);
    } finally {
      if (ticket === searches) searching = false;
    }
  }

  function say(text: string, error = false) {
    message = text;
    failed = error;
  }

  async function attempt(action: () => Promise<string>) {
    busy = true;
    try {
      say(await action());
    } catch (e) {
      say(craftsError(e), true);
      await load();
    } finally {
      busy = false;
    }
  }

  const add = (item: CatalogueItem) =>
    attempt(async () => {
      const added = await backend.put(item.id, null, '');
      show([...crafts.filter((c) => c.item.id !== item.id), added], item.id);
      return `Added ${item.name}. Say which profession makes it, or add a note, below.`;
    });

  const save = (c: MyCraft) =>
    attempt(async () => {
      const d = drafts[c.item.id];
      const saved = await backend.put(c.item.id, d.profession || null, d.note.trim());
      show(crafts.map((x) => (x.item.id === c.item.id ? saved : x)), c.item.id);
      return `Saved ${c.item.name}.`;
    });

  const remove = (c: MyCraft) =>
    attempt(async () => {
      await backend.remove(c.item.id);
      show(crafts.filter((x) => x.item.id !== c.item.id));
      return `Took ${c.item.name} off your list.`;
    });
</script>

<div class="crafts" role="group" aria-labelledby="crafts-h">
  <h3 id="crafts-h">Your high end crafts</h3>
  <p class="muted lede">
    Add the high end items you can make, such as flasks, crafted gear and engineering pieces, so guild mates can find
    you in <a href="{base}/crafters">Crafter Corner</a>. Every signed-in member can see this list.
  </p>

  {#if loadError}
    <p class="err" role="alert">{loadError}</p>
    <button class="btn" type="button" onclick={() => load()}>Try again</button>
  {:else if !loaded}
    <p class="muted" role="status">Loading…</p>
  {:else}
    <div class="search" role="search">
      <label for="crafts-q">Find an item to add</label>
      <input
        id="crafts-q"
        type="search"
        bind:value={query}
        oninput={typed}
        placeholder="Flask of the Titans, Lionheart Helm…"
        autocomplete="off"
        maxlength="80"
        disabled={full}
      />
      {#if full}<p class="muted small">You list {MAX_CRAFTS} items, the most there is room for. Take one off to add another.</p>{/if}
      {#if searching}<p class="muted small" role="status">Searching…</p>{/if}
      {#if searched && !searching}
        {#if results.length === 0}
          <p class="muted small" role="status">No items match “{searched}”.</p>
        {:else}
          <ul class="results" aria-label="Items matching {searched}">
            {#each results as item (item.id)}
              <li>
                <span class="item q{item.quality}">
                  <a href={wowheadItem(item.id)} target="_blank" rel="noopener noreferrer">{item.name}</a>
                  <span class="facts">{[qualityName(item.quality), itemFacts(item)].filter(Boolean).join(' · ')}</span>
                </span>
                <button class="btn" type="button" disabled={busy || full || listed.has(item.id)} onclick={() => add(item)}>
                  {listed.has(item.id) ? 'Listed' : 'Add'}<span class="sr-only">: {item.name}</span>
                </button>
              </li>
            {/each}
          </ul>
        {/if}
      {/if}
    </div>

    <p class="status" class:err={failed} class:ok={!failed && message} role="status">{message}</p>

    {#if crafts.length === 0}
      <p class="muted empty">You do not list anything yet. Find the first item above.</p>
    {:else}
      <ul class="mine" aria-label="Items you can craft">
        {#each crafts as c (c.item.id)}
          <li>
            <span class="item q{c.item.quality}">
              <a href={wowheadItem(c.item.id)} target="_blank" rel="noopener noreferrer">{c.item.name}</a>
              {#if qualityName(c.item.quality)}<span class="facts">{qualityName(c.item.quality)}</span>{/if}
            </span>
            {#if drafts[c.item.id]}
              <label>
                Profession
                <select bind:value={drafts[c.item.id].profession} disabled={busy}>
                  <option value="">Not given</option>
                  {#each CRAFTING_PROFESSIONS as p (p.id)}<option value={p.id}>{p.name}</option>{/each}
                </select>
              </label>
              <label class="note">
                <span>Note <span class="hint">optional</span></span>
                <input
                  type="text"
                  maxlength={NOTE_LIMIT}
                  placeholder="Bring the mats"
                  bind:value={drafts[c.item.id].note}
                  disabled={busy}
                />
              </label>
            {/if}
            <span class="row">
              <button class="btn primary" type="button" disabled={busy || !changed(c)} onclick={() => save(c)}>
                Save<span class="sr-only">: {c.item.name}</span>
              </button>
              <button class="btn" type="button" disabled={busy} onclick={() => remove(c)}>
                Remove<span class="sr-only">: {c.item.name}</span>
              </button>
            </span>
          </li>
        {/each}
      </ul>
    {/if}
  {/if}
</div>

<style>
  .crafts { display: grid; gap: 0.9rem; padding-top: 1rem; border-top: 1px solid var(--line); }
  .crafts h3 { margin: 0; }
  .lede { margin: 0; max-width: 62ch; }
  .search { display: grid; gap: 0.4rem; max-width: 40rem; }
  .search input { width: 100%; }
  .small { font-size: 0.85rem; margin: 0; }
  .status { margin: 0; min-height: 1.2em; font-size: 0.9rem; }
  .empty { margin: 0; }
  ul { list-style: none; margin: 0; padding: 0; }
  .results { display: grid; gap: 0.35rem; max-height: 22rem; overflow-y: auto; }
  .results li { display: flex; gap: 0.6rem; align-items: center; justify-content: space-between; }
  .results li { background: var(--surface); border: 1px solid var(--line); border-radius: 6px; padding: 0.45rem 0.6rem; }
  .mine { display: grid; gap: 0.6rem; }
  .mine li {
    display: flex;
    flex-wrap: wrap;
    align-items: end;
    gap: 0.5rem 1rem;
    padding-bottom: 0.6rem;
    border-bottom: 1px solid var(--line);
  }
  .mine .item { min-width: 12rem; flex: 1 1 12rem; align-self: center; }
  .mine label { display: grid; gap: 0.2rem; font-size: 0.9rem; }
  .mine .note { flex: 2 1 14rem; }
  .mine .note input { width: 100%; }
  .row { display: flex; gap: 0.4rem; }
  .hint { color: var(--muted); font-size: 0.8rem; }
  .item { display: grid; gap: 0.1rem; min-width: 0; border-left: 3px solid var(--line); padding-left: 0.5rem; }
  .item a { font-weight: 700; text-decoration: none; overflow-wrap: anywhere; color: var(--cream); }
  .item a:hover { text-decoration: underline; }
  /* The game's quality colour as a bar beside the name, as on the loot list. */
  .q2 { border-left-color: #1eff00; }
  .q3 { border-left-color: #0070dd; }
  .q4 { border-left-color: #a335ee; }
  .q5, .q6 { border-left-color: #ff8000; }
  .facts { font-size: 0.8rem; color: var(--muted); }
  .sr-only { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
</style>
