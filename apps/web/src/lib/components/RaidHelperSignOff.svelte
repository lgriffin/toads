<script lang="ts">
  import { absenceError, nightLabel, signOffLine, type AbsencesBackend, type SignOffPlan } from '$lib/absences';

  // Signs off a night's absences on its Raid-Helper event (docs/absences.md "Raid-Helper"): the officer pastes the
  // event's link, checks who it would sign off, then sends. The API refuses anyone but that night's officers, an event
  // on another night or server, and one already past.
  let { backend, day, name }: { backend: AbsencesBackend; day: string; name: string } = $props();

  let connected = $state<boolean | null>(null);
  let event = $state('');
  let plan = $state<SignOffPlan | null>(null);
  // The event text the plan was read for: editing the link drops the plan, so Send always matches what was checked.
  let planned = $state('');
  let busy = $state(false);
  let error = $state('');

  $effect(() => {
    const d = day;
    connected = null;
    backend.raidHelperConnected(d).then(
      (c) => (connected = c),
      () => (connected = false)
    );
  });

  const toSend = $derived(plan ? plan.sign_offs.filter((s) => s.outcome === 'planned').length : 0);
  // Sending again only retries what Raid-Helper turned down: the rest reads as already Absence.
  const failed = $derived(plan ? plan.sign_offs.filter((s) => s.outcome === 'failed').length : 0);
  const sent = $derived(plan ? plan.sign_offs.some((s) => s.outcome === 'sent') : false);

  async function run(step: 'plan' | 'send', e?: SubmitEvent) {
    e?.preventDefault();
    const text = event.trim();
    if (!text || busy) return;
    busy = true;
    error = '';
    try {
      plan = step === 'plan' ? await backend.raidHelperPlan(day, text) : await backend.raidHelperSend(day, text);
      planned = text;
    } catch (err) {
      plan = null;
      error = absenceError(err);
    } finally {
      busy = false;
    }
  }

  $effect(() => {
    if (plan && event.trim() !== planned) plan = null;
  });
</script>

<section class="rh" aria-labelledby="rh-{day}-h">
  <h3 id="rh-{day}-h">Sign off on Raid-Helper</h3>
  {#if connected === false}
    <p class="muted">
      Raid-Helper is not connected yet. A super admin adds the server's Raid-Helper API key (from <code>/apikey</code> in
      Discord) to the hub; see the admin guide.
    </p>
  {:else}
    <p class="muted">
      Paste the link to a {name} Raid-Helper event. Everyone with an absence that night who has not answered the event
      yet is signed up as Absence. Anyone who has answered keeps their own answer. Notes stay on the hub.
    </p>
    <form class="pick" onsubmit={(e) => run('plan', e)}>
      <div class="field grow">
        <label for="rh-event-{day}">Raid-Helper event link or id</label>
        <input
          id="rh-event-{day}"
          bind:value={event}
          inputmode="url"
          autocomplete="off"
          placeholder="https://raid-helper.dev/event/1300000000000000000"
          disabled={connected === null}
        />
      </div>
      <button class="btn" type="submit" disabled={busy || !event.trim() || connected === null}>Check</button>
    </form>

    {#if error}<p class="err" role="alert">{error}</p>{/if}

    {#if plan}
      <div class="plan" aria-live="polite">
        <p>
          <strong>{plan.title || 'Raid-Helper event'}</strong>, <time datetime={plan.night}>{nightLabel(plan.night)}</time>
        </p>
        {#if !plan.sign_offs.length}
          <p class="muted">Nobody has reported an absence for that night.</p>
        {:else}
          <ul>
            {#each plan.sign_offs as s (s.member_id)}
              <li class:failed={s.outcome === 'failed'} class:done={s.outcome === 'sent' || s.action === 'already'}>
                <strong>{s.member_name || 'A member'}</strong>
                <span>{signOffLine(s)}</span>
              </li>
            {/each}
          </ul>
        {/if}
        {#if toSend}
          <button class="btn primary" type="button" disabled={busy} onclick={() => run('send')}>
            Sign off {toSend} {toSend === 1 ? 'raider' : 'raiders'}
          </button>
        {:else if failed}
          <p class="err" role="alert">Raid-Helper turned down {failed === 1 ? 'one sign-off' : `${failed} sign-offs`}.</p>
          <button class="btn primary" type="button" disabled={busy} onclick={() => run('send')}>Try {failed === 1 ? 'it' : 'them'} again</button>
        {:else if sent}
          <p class="ok" role="status">Done. Check again any time; sending twice changes nothing.</p>
        {/if}
      </div>
    {/if}
  {/if}
</section>

<style>
  .rh { display: grid; gap: 0.75rem; }
  h3 { font-size: 1.15rem; margin: 0; }
  .muted { margin: 0; }
  .pick { display: flex; flex-wrap: wrap; gap: 0.6rem 0.9rem; align-items: flex-end; }
  .pick .grow { flex: 1 1 18rem; }
  .pick .grow input { width: 100%; }
  .plan { display: grid; gap: 0.6rem; }
  .plan p { margin: 0; }
  .plan ul { list-style: none; margin: 0; padding: 0; display: grid; gap: 0.35rem; }
  .plan li {
    display: grid;
    grid-template-columns: minmax(7rem, 12rem) minmax(0, 1fr);
    gap: 0.75rem;
    padding: 0.45rem 0;
    border-top: 1px solid var(--line);
  }
  .plan li span { color: var(--muted); }
  .plan li.done span { color: var(--text); }
  .plan li.failed span { color: var(--bad-text); }
  .plan .btn { justify-self: start; }
  @media (max-width: 30rem) {
    .plan li { grid-template-columns: 1fr; gap: 0.15rem; }
  }
</style>
