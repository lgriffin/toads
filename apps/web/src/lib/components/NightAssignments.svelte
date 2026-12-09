<script lang="ts">
  import { base } from '$app/paths';
  import { hubAssignments, type AssignmentSheet } from '$lib/assignments';
  import { previewAssignments } from '$lib/preview/assignments-fake';
  import AssignmentSheetView from './AssignmentSheetView.svelte';

  // The Raid page's assignments (docs/assignments.md): the sheets the night's officers share, read only. Officers also
  // see their unshared sheets here, marked, and a way to the editor. Nothing shows for someone the hub refuses.
  let { day, name, officer = false, dusk = false }: { day: string; name: string; officer?: boolean; dusk?: boolean } =
    $props();

  const backend = __PREVIEW__ ? previewAssignments : hubAssignments();
  let sheets = $state<AssignmentSheet[] | null>(null);
  let failed = $state(false);
  let picked = $state<number | null>(null);

  $effect(() => {
    const showing = day;
    sheets = null;
    failed = false;
    picked = null;
    backend.sheets(showing).then(
      (n) => {
        if (showing === day) sheets = n.sheets;
      },
      () => {
        if (showing === day) failed = true;
      }
    );
  });
  const shown = $derived(sheets?.find((s) => s.id === picked) ?? sheets?.[0] ?? null);
</script>

{#if !failed}
  <section class="band" class:dusk aria-labelledby="assign-h">
    <div class="head">
      <h2 id="assign-h">Assignments</h2>
      {#if sheets?.length}
        <p>Who does what tonight, from {name}’s officers. Names are in class colours; markers are the raid targets.</p>
      {:else if sheets}
        <p>{name}’s officers have not shared any assignments yet.</p>
      {/if}
    </div>
    {#if sheets === null}
      <p class="muted" role="status">Loading…</p>
    {:else if shown}
      {#if sheets.length > 1}
        <div class="tabs" role="group" aria-label="Assignment sheets">
          {#each sheets as s (s.id)}
            <button type="button" class="ghost" aria-pressed={s.id === shown.id} onclick={() => (picked = s.id)}>
              {s.title}{#if officer && !s.shared}<span class="draft"> (officers only)</span>{/if}
            </button>
          {/each}
        </div>
      {/if}
      <div class="card">
        <h3 class="title">
          {shown.title}
          {#if officer && !shown.shared}<span class="pill">Officers only</span>{/if}
        </h3>
        <AssignmentSheetView sheet={shown} />
      </div>
    {/if}
    {#if officer}
      <a class="medal edit" href="{base}/officers/nights/{day}/assignments/">Edit {name}’s assignments</a>
    {/if}
  </section>
{/if}

<style>
  .tabs { display: flex; flex-wrap: wrap; gap: 0.4rem; }
  .tabs [aria-pressed='true'] { border-color: var(--teal); color: var(--cream); background: color-mix(in srgb, var(--teal) 18%, transparent); }
  .draft { color: var(--muted); font-size: 0.85em; }
  .card { padding: 1rem 1.1rem; display: grid; gap: 0.75rem; }
  .title { margin: 0; display: flex; flex-wrap: wrap; gap: 0.5rem; align-items: center; }
  .edit { justify-self: start; }
</style>
