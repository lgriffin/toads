<script lang="ts">
  import '@fontsource/alegreya-sans/400.css';
  import '@fontsource/alegreya-sans/700.css';
  import '$lib/pond.css';
  import { base } from '$app/paths';
  import { onMount } from 'svelte';
  import { getSession, type Session } from '$lib/api';
  import { dayName, raidDaysOf } from '$lib/absences';
  import { hubAssignments } from '$lib/assignments';
  import { dayToad } from '$lib/raid-page';
  import { previewRaidSession } from '$lib/preview/absences-fake';
  import { previewAssignments } from '$lib/preview/assignments-fake';
  import { previewSession } from '$lib/preview/session.svelte';
  import AssignmentsEditor from '$lib/components/AssignmentsEditor.svelte';
  import PondHero from '$lib/components/PondHero.svelte';

  // One raid night's assignment sheets, for its officers only (docs/assignments.md). Another night's officers get a
  // refusal and none of its content; the API checks every call against the night in the path.
  let { data }: { data: { day: string } } = $props();
  let session = $state<Session | null | undefined>(undefined);
  onMount(async () => {
    if (!__PREVIEW__) session = await getSession().catch(() => null);
  });
  const raidDays = $derived(raidDaysOf(__PREVIEW__ ? previewRaidSession(previewSession.role) : session));
  const ready = $derived(__PREVIEW__ ? previewSession.ready : session !== undefined);
  const day = $derived(data.day);
  const name = $derived(dayName(day, raidDays.names));
  const runs = $derived(raidDays.officerDays.includes(day));
  const backend = __PREVIEW__ ? previewAssignments : hubAssignments();
</script>

<svelte:head><title>{runs ? `${name} assignments` : 'Assignments'} · toads</title></svelte:head>

{#if !ready}
  <p class="muted" role="status">Loading…</p>
{:else if !runs}
  <section class="card none" aria-labelledby="none-h">
    <h1 id="none-h">Assignments</h1>
    <p>These are another raid night's assignments, for its own officers. Yours are on the <a href="{base}/officers/">Officer console</a>.</p>
  </section>
{:else}
  {#key day}
  <div class="pond-page">
    <PondHero
      title="{name} assignments"
      line="Raid assignments"
      lede="Who judges, curses, kicks and innervates, who heals and tanks what, and who crowd controls which marker. Only {name}'s officers change them; raiders see the sheets you share on the Raid page."
      toads={[dayToad(day, name)]}
    >
      <a class="ghost" href="{base}/officers/nights/{day}/">{name}’s officer section</a>
      <a class="ghost" href="{base}/raid/">The Raid page</a>
    </PondHero>
    <div class="band"><AssignmentsEditor {backend} {day} dayName={name} /></div>
  </div>
  {/key}
{/if}

<style>
  .none { max-width: 40rem; margin: 2rem auto; }
</style>
