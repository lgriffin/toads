<script lang="ts">
  import { absenceError, isoDate, NOTE_LIMIT, rangeLabel, type AbsencesBackend } from '$lib/absences';
  import type { CompBackend, PoolEntry } from '$lib/comp';

  // A night's officers add an absence for one of its raiders, say when someone tells them in Discord instead of using
  // the hub (docs/absences.md "Adding an absence for someone"). The raider sees it on Me as added by the officer and can
  // change or cancel it. The API refuses anyone but that night's officers and a member not on the night's roster.
  let {
    backend,
    comps,
    day,
    name,
    onadded
  }: { backend: AbsencesBackend; comps: CompBackend; day: string; name: string; onadded?: () => void } = $props();

  let roster = $state<PoolEntry[]>([]);
  let rosterError = $state('');
  let member = $state('');
  let first = $state('');
  let last = $state('');
  let note = $state('');
  let busy = $state(false);
  let message = $state('');
  let failed = $state(false);
  const today = isoDate(new Date());

  $effect(() => {
    const d = day;
    roster = [];
    rosterError = '';
    comps.pool(d).then(
      (p) => (roster = p),
      (e) => (rosterError = absenceError(e))
    );
  });

  async function add(e: SubmitEvent) {
    e.preventDefault();
    if (!member || !first || !note.trim() || busy) return;
    busy = true;
    message = '';
    try {
      const a = await backend.reportFor(day, Number(member), {
        first_date: first,
        last_date: last || undefined,
        note: note.trim()
      });
      failed = false;
      message = `Added an absence for ${a.member_name || 'them'}, ${rangeLabel(a)}.`;
      member = '';
      first = '';
      last = '';
      note = '';
      onadded?.();
    } catch (err) {
      failed = true;
      message = absenceError(err);
    } finally {
      busy = false;
    }
  }
</script>

<section class="for" aria-labelledby="for-{day}-h">
  <h3 id="for-{day}-h">Add an absence for a raider</h3>
  <p class="muted">For when someone tells you rather than the hub. They see it on Me and can change or cancel it.</p>
  {#if rosterError}
    <p class="err" role="alert">{rosterError}</p>
  {:else}
    <form onsubmit={add}>
      <div class="field">
        <label for="for-who-{day}">Raider</label>
        <select id="for-who-{day}" bind:value={member} required>
          <option value="" disabled>Pick someone on {name}</option>
          {#each roster as r (r.member_id)}<option value={String(r.member_id)}>{r.name}</option>{/each}
        </select>
      </div>
      <div class="field">
        <label for="for-first-{day}">From</label>
        <input id="for-first-{day}" type="date" min={today} bind:value={first} required />
      </div>
      <div class="field">
        <label for="for-last-{day}">To</label>
        <input id="for-last-{day}" type="date" min={first || today} bind:value={last} />
      </div>
      <div class="field grow">
        <label for="for-note-{day}">Note</label>
        <input id="for-note-{day}" bind:value={note} maxlength={NOTE_LIMIT} placeholder="Told me in Discord: away for work" required />
      </div>
      <button class="btn primary" type="submit" disabled={busy || !member || !first || !note.trim()}>Add absence</button>
    </form>
    <p class="status" class:err={failed} class:ok={!failed && message} role="status">{message}</p>
  {/if}
</section>

<style>
  .for { display: grid; gap: 0.75rem; }
  h3 { font-size: 1.15rem; margin: 0; }
  .muted, .status { margin: 0; }
  form { display: flex; flex-wrap: wrap; gap: 0.6rem 0.9rem; align-items: flex-end; }
  .grow { flex: 1 1 16rem; }
  .grow input { width: 100%; }
</style>
