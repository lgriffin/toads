<script lang="ts">
  import {
    GROUPS,
    GROUP_NOTES_LIMIT,
    MARKERS,
    NOTES_LIMIT,
    ROWS_LIMIT,
    SECTIONS,
    TITLE_LIMIT,
    TO_LIMIT,
    WHO_LIMIT,
    assignmentsError,
    colourOf,
    editableGroups,
    fillFromRoster,
    filledGroups,
    readExport,
    type AssignmentGroup,
    type AssignmentSheet,
    type AssignmentsBackend,
    type GroupSpec
  } from '$lib/assignments';
  import { ROLES } from '$lib/comp';
  import AssignmentSheetView from './AssignmentSheetView.svelte';

  // A raid night's assignment sheets, for its officers (docs/assignments.md): start a sheet, load its roster from a
  // Raid-Helper export, fill in every group with a free-form notes box each, share it with the night's raiders and post
  // it to Discord with the Toad Bot's /postassigns. The API checks manage_assignments on every call.
  let { backend, day, dayName }: { backend: AssignmentsBackend; day: string; dayName: string } = $props();

  let sheets = $state<AssignmentSheet[]>([]);
  let loaded = $state(false);
  let loadError = $state('');
  let selectedId = $state<number | null>(null);
  let message = $state('');
  let failed = $state(false);
  let busy = $state(false);
  let previewing = $state(false);

  // The sheet being edited.
  let title = $state('');
  let shared = $state(false);
  let notes = $state('');
  let groups = $state<Record<string, AssignmentGroup>>({});
  let revision = $state(0);

  // A new sheet.
  let newTitle = $state('');
  let copyOf = $state<number | ''>('');
  let confirmDelete = $state(false);
  let skipped = $state<{ name: string; reason: string }[]>([]);

  const selected = $derived(sheets.find((s) => s.id === selectedId) ?? null);
  const roster = $derived(selected?.roster ?? []);
  const draft = $derived(
    JSON.stringify({ title: title.trim(), shared, notes: notes.trim(), groups: filledGroups(groups) })
  );
  const saved = $derived(
    selected
      ? JSON.stringify({ title: selected.title, shared: selected.shared, notes: selected.notes, groups: filledGroups(editableGroups(selected)) })
      : draft
  );
  const dirty = $derived(selected !== null && draft !== saved);
  const pending = $derived(roster.filter((e) => !e.confirmed).length);
  const byRole = $derived(
    ROLES.map((r) => ({ ...r, people: roster.filter((e) => e.role === r.id) })).filter((r) => r.people.length)
  );

  function say(text: string, error = false) {
    message = text;
    failed = error;
  }

  function open(sheet: AssignmentSheet | null) {
    selectedId = sheet?.id ?? null;
    title = sheet?.title ?? '';
    shared = sheet?.shared ?? false;
    notes = sheet?.notes ?? '';
    groups = sheet ? editableGroups(sheet) : {};
    revision = sheet?.revision ?? 0;
    confirmDelete = false;
    skipped = [];
    previewing = false;
  }

  function keep(sheet: AssignmentSheet) {
    sheets = sheets.some((s) => s.id === sheet.id) ? sheets.map((s) => (s.id === sheet.id ? sheet : s)) : [sheet, ...sheets];
  }

  let loads = 0;
  async function load(pick: number | null = null) {
    const ticket = ++loads;
    try {
      const night = await backend.sheets(day);
      if (ticket !== loads) return;
      sheets = night.sheets;
      loadError = '';
      open(sheets.find((s) => s.id === pick) ?? sheets[0] ?? null);
    } catch (e) {
      if (ticket !== loads) return;
      loadError = assignmentsError(e);
    } finally {
      if (ticket === loads) loaded = true;
    }
  }
  $effect(() => {
    void day;
    sheets = [];
    loaded = false;
    message = '';
    open(null);
    load();
  });

  function pick(id: number) {
    if (busy) return;
    if (dirty && !confirm('Leave this sheet without saving your changes?')) return;
    open(sheets.find((s) => s.id === id) ?? null);
    message = '';
  }

  async function create(e: SubmitEvent) {
    e.preventDefault();
    if (!newTitle.trim() || busy) return;
    if (dirty && !confirm('Start a new sheet without saving your changes to this one?')) return;
    busy = true;
    try {
      const sheet = await backend.create(day, newTitle.trim(), copyOf === '' ? undefined : copyOf);
      keep(sheet);
      open(sheet);
      newTitle = '';
      copyOf = '';
      say(`Started sheet ${sheet.id}, ${sheet.title}.`);
    } catch (err) {
      say(assignmentsError(err), true);
    } finally {
      busy = false;
    }
  }

  async function save() {
    if (!selected || busy) return;
    const id = selected.id;
    busy = true;
    try {
      const sheet = await backend.save(day, id, {
        revision,
        title: title.trim(),
        shared,
        notes: notes.trim(),
        groups: filledGroups(groups)
      });
      keep(sheet);
      open(sheet);
      say(shared ? `Saved. ${dayName}'s raiders see it on the Raid page.` : 'Saved. Only officers see it until you share it.');
    } catch (err) {
      say(assignmentsError(err), true);
    } finally {
      busy = false;
    }
  }

  async function remove() {
    if (!selected || busy) return;
    const { id, title: gone } = selected;
    busy = true;
    try {
      await backend.remove(day, id);
      sheets = sheets.filter((s) => s.id !== id);
      say(`Deleted ${gone}.`);
      open(sheets[0] ?? null);
    } catch (err) {
      say(assignmentsError(err), true);
    } finally {
      busy = false;
    }
  }

  async function importRoster(e: Event) {
    const input = e.currentTarget as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (!file || !selected || busy) return;
    const id = selected.id;
    if (file.size > 512 * 1024) return say('That file is too big to be a Raid-Helper export.', true);
    const data = readExport(await file.text());
    if (!data) return say('That file is not a Raid-Helper export (it is not JSON).', true);
    busy = true;
    try {
      const answer = await backend.roster(day, id, data);
      const mine = sheets.find((s) => s.id === id);
      if (!dirty || !mine || selectedId !== id) {
        // Nothing typed and unsaved here: take the sheet as the hub has it now.
        keep(answer.sheet);
        if (selectedId === id) open(answer.sheet);
      } else {
        // Only the roster changes: what the officer has typed, and the revision they started from, stay.
        const { roster, roster_source, roster_imported_at } = answer.sheet;
        keep({ ...mine, roster, roster_source, roster_imported_at });
      }
      skipped = answer.skipped;
      say(`Loaded ${answer.sheet.roster.length} sign-ups from Raid-Helper.`);
    } catch (err) {
      say(assignmentsError(err), true);
    } finally {
      busy = false;
    }
  }

  function addRow(spec: GroupSpec) {
    const group = groups[spec.id];
    if (group.rows.length < ROWS_LIMIT) group.rows.push({ who: '', to: '', marker: '' });
  }

  function fill(spec: GroupSpec) {
    groups[spec.id].rows = fillFromRoster(spec, roster, groups[spec.id].rows);
  }

  const fits = (spec: GroupSpec) =>
    roster.some((e) => spec.classes.includes(e.wow_class) || spec.roles.includes(e.role));
  const tint = (name: string) => {
    const c = colourOf(roster, name);
    return c ? `--c: ${c}` : undefined;
  };

  $effect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    addEventListener('beforeunload', warn);
    return () => removeEventListener('beforeunload', warn);
  });
</script>

<div class="assignments">
  <div class="head">
    <h2>{dayName}'s assignment sheets</h2>
    <p>
      One sheet per raid or boss. Load who signed up from a Raid-Helper export, fill in each group and its notes, then
      share it with {dayName}'s raiders or post it in Discord with the Toad Bot.
    </p>
  </div>

  {#if loadError}
    <p class="err" role="alert">{loadError} <button class="ghost" type="button" onclick={() => load(selectedId)}>Try again</button></p>
  {:else if !loaded}
    <p class="muted" role="status">Loading…</p>
  {:else}
    <div class="bar">
      {#if sheets.length}
        <div class="field pick">
          <label for="sheet-pick">Sheet</label>
          <select id="sheet-pick" value={selectedId} disabled={busy} onchange={(e) => pick(Number(e.currentTarget.value))}>
            {#each sheets as s (s.id)}
              <option value={s.id}>{s.id} · {s.title}{s.shared ? ' (shared)' : ''}</option>
            {/each}
          </select>
        </div>
      {/if}
      <form class="new" onsubmit={create}>
        <div class="field">
          <label for="new-title">New sheet</label>
          <input id="new-title" bind:value={newTitle} maxlength={TITLE_LIMIT} placeholder="Raid or boss, such as Molten Core" />
        </div>
        {#if sheets.length}
          <div class="field">
            <label for="copy-of">Start from</label>
            <select id="copy-of" bind:value={copyOf}>
              <option value="">An empty sheet</option>
              {#each sheets as s (s.id)}<option value={s.id}>A copy of {s.id} · {s.title}</option>{/each}
            </select>
          </div>
        {/if}
        <button class="medal" type="submit" disabled={busy || !newTitle.trim()}>Start the sheet</button>
      </form>
    </div>

    <p class="status" class:err={failed} class:ok={!failed && message} role="status">{message}</p>

    {#if !selected}
      <p class="muted">{dayName} has no assignment sheets yet. Start one above.</p>
    {:else}
      <div class="sheet-head card">
        <div class="field grow">
          <label for="sheet-title">Title of sheet {selected.id}</label>
          <input id="sheet-title" bind:value={title} maxlength={TITLE_LIMIT} />
        </div>
        <label class="check">
          <input type="checkbox" bind:checked={shared} />
          Show it to {dayName}'s raiders on the Raid page
        </label>
        <p class="hint">
          Post it in Discord: <code>/postassigns night:{dayName} sheet:{selected.id}</code>
          {#if backend.imageUrl(day, selected.id)}
            · <a href={backend.imageUrl(day, selected.id)} target="_blank" rel="noopener">Open the picture it posts</a>
          {/if}
          {#if selected.updated_by}· Last changed by {selected.updated_by}{/if}
        </p>
        <div class="delete">
          {#if confirmDelete}
            <span>Delete {selected.title} for good?</span>
            <button class="ghost danger" type="button" onclick={remove} disabled={busy}>Delete it</button>
            <button class="ghost" type="button" onclick={() => (confirmDelete = false)}>Keep it</button>
          {:else}
            <button class="ghost danger" type="button" onclick={() => (confirmDelete = true)}>Delete the sheet</button>
          {/if}
        </div>
      </div>

      <section class="card roster" aria-labelledby="roster-h">
        <div class="roster-head">
          <h3 id="roster-h">Roster</h3>
          <label class="ghost file">
            {roster.length ? 'Load a new Raid-Helper export' : 'Load a Raid-Helper export'}
            <input class="sr-only" type="file" accept=".json,application/json" onchange={importRoster} disabled={busy} />
          </label>
        </div>
        {#if roster.length}
          <p class="hint">
            {roster.length} signed up{selected.roster_imported_at ? `, loaded ${new Date(selected.roster_imported_at).toLocaleString()}` : ''}.
            {#if pending}{pending} not confirmed yet, marked ?. Load the export again once they confirm.{/if}
            Their names come up as you type, in their class colours. Anyone else can be typed in too.
          </p>
          <div class="roles">
            {#each byRole as r (r.id)}
              <div>
                <h4>{r.label} <span class="muted">{r.people.length}</span></h4>
                <ul>
                  {#each r.people as person, i (i)}
                    <li class="classed" class:pending={!person.confirmed} style={tint(person.name)}>
                      {person.name}{#if !person.confirmed}<span title="Not confirmed yet"> ?</span>{/if}
                    </li>
                  {/each}
                </ul>
              </div>
            {/each}
          </div>
        {:else}
          <p class="hint">
            In Raid-Helper, export the event's sign-ups (or the composition) as JSON and load the file here, or send it to
            the Toad Bot with <code>/raidhelper roster</code>. Names can also be typed in by hand.
          </p>
        {/if}
        {#if skipped.length}
          <details>
            <summary>{skipped.length} sign-ups left out</summary>
            <ul class="skipped">{#each skipped as s, i (i)}<li>{s.name}: {s.reason}</li>{/each}</ul>
          </details>
        {/if}
      </section>

      <datalist id="roster-{day}">
        {#each roster as person, i (i)}<option value={person.name}></option>{/each}
      </datalist>

      <div class="field">
        <label for="sheet-notes">Notes for the whole raid</label>
        <textarea id="sheet-notes" rows="3" bind:value={notes} maxlength={NOTES_LIMIT} placeholder="Consumables, pulls, anything every raider should read"></textarea>
      </div>

      {#each SECTIONS as section (section.id)}
        <section class="section" aria-labelledby="sec-{section.id}">
          <h3 id="sec-{section.id}">{section.name}</h3>
          <div class="groups">
            {#each GROUPS.filter((g) => g.section === section.id) as spec (spec.id)}
              {@const group = groups[spec.id]}
              <fieldset class="group">
                <legend>{spec.name}</legend>
                {#if group.rows.length}
                  <div class="cols" class:marked={spec.marker} class:to={spec.to} aria-hidden="true">
                    {#if spec.marker}<span>Mark</span>{/if}<span>{spec.who}</span>{#if spec.to}<span>{spec.to}</span>{/if}<span></span>
                  </div>
                {/if}
                {#each group.rows as row, i (i)}
                  <div class="row" class:marked={spec.marker} class:to={spec.to}>
                    {#if spec.marker}
                      <select class="mk" aria-label="{spec.name} line {i + 1} marker" bind:value={row.marker}>
                        <option value="">None</option>
                        {#each MARKERS as m (m.id)}<option value={m.id}>{m.name}</option>{/each}
                      </select>
                    {/if}
                    <input
                      aria-label="{spec.name} line {i + 1} {spec.who.toLowerCase()}"
                      class="classed who"
                      placeholder={spec.who}
                      style={tint(row.who)}
                      list="roster-{day}"
                      maxlength={WHO_LIMIT}
                      bind:value={row.who}
                    />
                    {#if spec.to}
                      <input
                        aria-label="{spec.name} line {i + 1} {spec.to.toLowerCase()}"
                        class="classed given"
                        placeholder={spec.to}
                        style={tint(row.to)}
                        list="roster-{day}"
                        maxlength={TO_LIMIT}
                        bind:value={row.to}
                      />
                    {/if}
                    <button class="x" type="button" aria-label="Remove {spec.name} line {i + 1}" onclick={() => group.rows.splice(i, 1)}>✕</button>
                  </div>
                {/each}
                <div class="acts">
                  <button class="ghost" type="button" onclick={() => addRow(spec)} disabled={group.rows.length >= ROWS_LIMIT}>Add a line</button>
                  {#if fits(spec)}<button class="ghost" type="button" onclick={() => fill(spec)}>Fill from roster</button>{/if}
                </div>
                <textarea aria-label="{spec.name} notes" rows="2" maxlength={GROUP_NOTES_LIMIT} bind:value={group.notes} placeholder="Notes for {spec.name.toLowerCase()}"></textarea>
              </fieldset>
            {/each}
          </div>
        </section>
      {/each}

      <div class="savebar">
        <button class="medal" type="button" onclick={save} disabled={busy || !dirty || !title.trim()}>{dirty ? 'Save the sheet' : 'Saved'}</button>
        <button class="ghost" type="button" onclick={() => (previewing = !previewing)}>{previewing ? 'Hide the preview' : 'Preview'}</button>
      </div>
      {#if previewing}
        <div class="card preview">
          <AssignmentSheetView sheet={{ ...selected, title, shared, notes: notes.trim(), groups: filledGroups(groups) }} />
        </div>
      {/if}
    {/if}
  {/if}
</div>

<style>
  .assignments { display: grid; gap: 1rem; }
  .head { display: grid; gap: 0.25rem; }
  .head h2 { margin: 0; font-family: 'Cinzel', Georgia, serif; font-size: 1.3rem; color: var(--bronze-hi); letter-spacing: 0.03em; }
  .head p { margin: 0; max-width: 66ch; }
  .bar { display: flex; flex-wrap: wrap; gap: 1rem 2rem; align-items: end; }
  .pick select { min-width: min(100%, 18rem); }
  .new { display: flex; flex-wrap: wrap; gap: 0.6rem; align-items: end; }
  .new input { min-width: min(100%, 18rem); }
  .status { margin: 0; min-height: 1.2em; font-size: 0.9rem; }
  .sheet-head { display: flex; flex-wrap: wrap; gap: 0.75rem 1.5rem; align-items: end; }
  .grow { flex: 1 1 18rem; }
  .check { display: flex; gap: 0.5rem; align-items: center; min-height: 2.75rem; }
  .sheet-head .hint { flex-basis: 100%; margin: 0; }
  code { font-size: 0.85em; padding: 0.05rem 0.3rem; border-radius: 4px; background: color-mix(in srgb, var(--line) 50%, transparent); overflow-wrap: anywhere; }
  .roster { display: grid; gap: 0.6rem; }
  .roster-head { display: flex; flex-wrap: wrap; gap: 0.6rem; align-items: center; justify-content: space-between; }
  .roster h3, .roster h4 { margin: 0; }
  .roster .hint { margin: 0; }
  .file {
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    min-height: 2.75rem;
    padding: 0.4rem 1.1rem;
    border: 1px solid var(--bronze);
    border-radius: 999px;
  }
  .file:focus-within { outline: 2px solid var(--teal); outline-offset: 2px; }
  .roles { display: grid; gap: 0.75rem; grid-template-columns: repeat(auto-fill, minmax(min(100%, 11rem), 1fr)); }
  .roles h4 { font-size: 0.9rem; margin-bottom: 0.25rem; }
  .roles ul { list-style: none; margin: 0; padding: 0; display: flex; flex-wrap: wrap; gap: 0.2rem 0.6rem; font-size: 0.9rem; }
  .skipped { margin: 0.4rem 0 0; font-size: 0.85rem; }
  .roles .pending { opacity: 0.7; font-style: italic; }
  .classed { color: color-mix(in srgb, var(--c, var(--cream)) var(--class-mix), var(--cream)); font-weight: 600; }
  .section { display: grid; gap: 0.75rem; }
  .section h3 { margin: 0; padding: 0.35rem 0.6rem; font-size: 1.05rem; background: color-mix(in srgb, var(--surface) 80%, var(--line)); border-bottom: 3px solid #be1e1e; }
  .groups { display: grid; gap: 1rem; grid-template-columns: repeat(auto-fill, minmax(min(100%, 24rem), 1fr)); align-items: start; }
  .group { display: grid; gap: 0.4rem; margin: 0; padding: 0.6rem 0.7rem 0.7rem; border: 1px solid var(--line); border-radius: 8px; background: var(--surface); min-width: 0; }
  .group legend { font-weight: 700; padding: 0 0.3rem; }
  .cols, .row { display: grid; gap: 0.35rem; grid-template-columns: minmax(0, 1fr) 2.5rem; align-items: center; }
  .cols { font-size: 0.75rem; color: var(--muted); }
  .to { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) 2.5rem; }
  .marked { grid-template-columns: 5.5rem minmax(0, 1fr) 2.5rem; }
  .marked.to { grid-template-columns: 5.5rem minmax(0, 1fr) minmax(0, 1fr) 2.5rem; }
  .row input, .row select { width: 100%; min-width: 0; }
  .row input::placeholder { color: var(--muted); font-weight: 400; opacity: 0.75; }
  .delete { flex-basis: 100%; display: flex; flex-wrap: wrap; gap: 0.5rem; align-items: center; }
  /* A phone: a marked line with a target takes two lines, the marker and person above what they are given. */
  @media (max-width: 34rem) {
    .cols.marked.to { display: none; }
    .row.marked.to { grid-template-columns: 5.5rem minmax(0, 1fr) 2.5rem; grid-template-areas: 'mk who x' '. given x'; }
    .row.marked.to .mk { grid-area: mk; }
    .row.marked.to .who { grid-area: who; }
    .row.marked.to .given { grid-area: given; }
    .row.marked.to .x { grid-area: x; align-self: stretch; }
    .row.marked.to + .row { margin-top: 0.4rem; }
  }
  .x { min-height: 2.5rem; border: 1px solid var(--line); background: none; color: var(--muted); border-radius: 6px; cursor: pointer; }
  .x:hover { color: var(--bad-text); border-color: var(--bad); }
  .acts { display: flex; flex-wrap: wrap; gap: 0.4rem; }
  .group textarea { width: 100%; }
  .savebar {
    position: sticky;
    bottom: 0;
    z-index: 2;
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem 0.75rem;
    align-items: center;
    padding: 0.75rem 0;
    background: var(--dusk);
    border-top: 1px solid var(--line);
  }
  .danger { color: var(--bad-text); border-color: var(--bad); }
  .preview { padding: 1rem; }
</style>
