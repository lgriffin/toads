<script lang="ts">
  import '@fontsource/alegreya-sans/400.css';
  import '@fontsource/alegreya-sans/700.css';
  import { base } from '$app/paths';
  import { onMount } from 'svelte';
  import { CRAFTING_PROFESSIONS, MIN_QUERY, craftsError, hubCrafts, type ItemCrafters } from '$lib/crafts';
  import { qualityName, wowheadItem } from '$lib/loot';
  import { describe, professionName } from '$lib/professions';
  import { previewCrafts } from '$lib/preview/crafts-fake';

  // Crafter Corner (docs/crafters.md): every signed-in member searches the items guild mates say they can craft on Me,
  // and sees who makes each one, the guild's crafters first. The API checks the member is signed in on every call.
  const backend = __PREVIEW__ ? previewCrafts : hubCrafts();

  let query = $state('');
  let profession = $state('');
  let found = $state<ItemCrafters[]>([]);
  let loaded = $state(false);
  let searching = $state(false);
  let error = $state('');
  // What the shown results are for, so "nothing matches" names the search that found nothing.
  let shownFor = $state({ query: '', profession: '' });

  let timer: ReturnType<typeof setTimeout> | undefined;
  let searches = 0;
  let tooShort = $state(false);
  function changed() {
    clearTimeout(timer);
    // A new ticket first, so an answer still on its way for the old search is dropped.
    const ticket = ++searches;
    const q = query.trim();
    tooShort = !!q && q.length < MIN_QUERY;
    if (tooShort) {
      searching = false;
      found = [];
      return;
    }
    timer = setTimeout(() => run(q, profession, ticket), 250);
  }
  async function run(q: string, prof: string, ticket: number) {
    searching = true;
    try {
      const result = await backend.find(q, prof);
      if (ticket !== searches) return;
      found = result;
      shownFor = { query: q, profession: prof };
      error = '';
    } catch (e) {
      if (ticket === searches) error = craftsError(e);
    } finally {
      if (ticket === searches) {
        searching = false;
        loaded = true;
      }
    }
  }
  onMount(() => run('', '', ++searches));

  const filtered = $derived(!!shownFor.query || !!shownFor.profession);
</script>

<svelte:head><title>Crafter Corner · toads</title></svelte:head>

<div class="crafters-page">
  <h1>Crafter Corner</h1>
  <p class="lede muted">
    Who in the guild can make the item you need. Search by the item’s name, or pick a profession to see everything its
    crafters list. Members list what they can craft on <a href="{base}/me#specs">Me</a>.
  </p>

  <form class="controls" role="search" onsubmit={(e) => { e.preventDefault(); changed(); }}>
    <label>
      Item
      <input
        type="search"
        bind:value={query}
        oninput={changed}
        placeholder="Flask of the Titans, Lionheart Helm…"
        autocomplete="off"
        maxlength="80"
      />
    </label>
    <label>
      Profession
      <select bind:value={profession} onchange={changed}>
        <option value="">Any</option>
        {#each CRAFTING_PROFESSIONS as p (p.id)}<option value={p.id}>{p.name}</option>{/each}
      </select>
    </label>
  </form>

  {#if error}
    <p class="err" role="alert">{error}</p>
  {:else if !loaded}
    <p class="muted" role="status">Loading…</p>
  {:else}
    <p class="muted small" role="status">
      {#if tooShort}Type at least {MIN_QUERY} letters to search.{:else if searching}Searching…{:else if found.length === 0}
        {#if filtered}
          Nobody lists {shownFor.query ? `an item matching “${shownFor.query}”` : 'anything'}{shownFor.profession ? ` for ${professionName(shownFor.profession)}` : ''} yet.
        {:else}
          Nobody lists anything they can craft yet. Be the first on <a href="{base}/me#specs">Me</a>.
        {/if}
      {:else}
        {found.length} {found.length === 1 ? 'item' : 'items'}{filtered ? '' : ' listed across the guild'}.
      {/if}
    </p>
    <ul class="items">
      {#each found as f (f.item.id)}
        <li class="card entry">
          <span class="item q{f.item.quality}">
            <a href={wowheadItem(f.item.id)} target="_blank" rel="noopener noreferrer">{f.item.name}</a>
            {#if qualityName(f.item.quality)}<span class="facts">{qualityName(f.item.quality)}{f.item.item_level > 0 ? ` · item level ${f.item.item_level}` : ''}</span>{/if}
          </span>
          <ul class="who" aria-label="Who crafts {f.item.name}">
            {#each f.crafters as c (c.member_id)}
              <li>
                <strong>{c.member_name}</strong>
                {#if c.guild_crafter}<span class="tag">Guild crafter</span>{/if}
                {#if c.profession}<span class="muted">{describe({ profession: c.profession, skill: c.skill, specialisation: c.specialisation })}</span>{/if}
                {#if c.note}<span class="note">“{c.note}”</span>{/if}
              </li>
            {/each}
          </ul>
        </li>
      {/each}
    </ul>
  {/if}
</div>

<style>
  .crafters-page { font-family: 'Alegreya Sans', system-ui, sans-serif; font-size: 1.05rem; }
  h1 { font-family: 'Cinzel', Georgia, serif; color: var(--bronze-hi); letter-spacing: 0.04em; }
  .lede { margin: -0.5rem 0 1.25rem; max-width: 62ch; }
  .controls { display: flex; flex-wrap: wrap; gap: 0.75rem 1rem; align-items: end; margin-block-end: 1rem; }
  .controls label { display: grid; gap: 0.25rem; font-size: 0.95rem; }
  .controls label:first-child { flex: 1 1 18rem; max-width: 32rem; }
  .controls input { width: 100%; }
  .small { font-size: 0.9rem; margin: 0 0 0.75rem; }
  ul { list-style: none; margin: 0; padding: 0; }
  .items { display: grid; gap: 0.8rem; grid-template-columns: repeat(auto-fit, minmax(min(100%, 22rem), 1fr)); align-items: start; }
  .entry { display: grid; gap: 0.6rem; margin: 0; }
  .who { display: grid; gap: 0.35rem; }
  .who li { display: flex; flex-wrap: wrap; gap: 0.2rem 0.5rem; align-items: baseline; }
  .note { font-size: 0.92rem; }
  .tag {
    padding: 0.05rem 0.45rem;
    border-radius: 999px;
    font-size: 0.75rem;
    font-weight: 600;
    background: color-mix(in srgb, var(--accent) 22%, var(--bg));
  }
  .item { display: grid; gap: 0.1rem; min-width: 0; border-left: 3px solid var(--line); padding-left: 0.5rem; }
  .item a { font-weight: 700; text-decoration: none; overflow-wrap: anywhere; color: var(--cream); font-size: 1.1rem; }
  .item a:hover { text-decoration: underline; }
  /* The game's quality colour as a bar beside the name, as on the loot list. */
  .q2 { border-left-color: #1eff00; }
  .q3 { border-left-color: #0070dd; }
  .q4 { border-left-color: #a335ee; }
  .q5, .q6 { border-left-color: #ff8000; }
  .facts { font-size: 0.8rem; color: var(--muted); }
</style>
