<script lang="ts">
  import { SECTIONS, colourOf, sectionGroups, type AssignmentSheet } from '$lib/assignments';
  import RaidMarker from './RaidMarker.svelte';

  // One assignment sheet, read only (docs/assignments.md): its notes, then each section's groups, with names in their
  // class colours from the sheet's roster and rows carrying their raid markers. The Raid page shows the night's shared
  // sheets this way.
  let { sheet }: { sheet: AssignmentSheet } = $props();
  const sections = $derived(
    SECTIONS.map((s) => ({ ...s, groups: sectionGroups(sheet, s.id) })).filter((s) => s.groups.length)
  );
  const tint = (name: string) => {
    const c = colourOf(sheet.roster, name);
    return c ? `--c: ${c}` : undefined;
  };
</script>

<div class="sheet">
  {#if sheet.notes}<p class="notes">{sheet.notes}</p>{/if}
  {#each sections as section (section.id)}
    <section class="section" aria-label={section.name}>
      <h3>{section.name}</h3>
      <div class="groups">
        {#each section.groups as { spec, group } (spec.id)}
          <div class="group">
            <h4>{spec.name}</h4>
            {#if group.rows.length}
              <ul>
                {#each group.rows as row, i (i)}
                  <li>
                    {#if spec.marker}<span class="mk">{#if row.marker}<RaidMarker marker={row.marker} />{/if}</span>{/if}
                    <span class="who" class:classed={tint(row.who)} style={tint(row.who)}>{row.who}</span>
                    {#if spec.to && row.to}
                      <span class="to" class:classed={tint(row.to)} style={tint(row.to)}>{row.to}</span>
                    {/if}
                  </li>
                {/each}
              </ul>
            {/if}
            {#if group.notes}<p class="gnotes">{group.notes}</p>{/if}
          </div>
        {/each}
      </div>
    </section>
  {:else}
    <p class="muted">Nothing assigned on this sheet yet.</p>
  {/each}
</div>

<style>
  .sheet { display: grid; gap: 1.25rem; }
  .notes { margin: 0; white-space: pre-line; max-width: 70ch; }
  .section { display: grid; gap: 0.6rem; }
  .section h3 {
    margin: 0;
    padding: 0.35rem 0.6rem;
    font-size: 1rem;
    background: color-mix(in srgb, var(--surface) 80%, var(--line));
    border-bottom: 3px solid #be1e1e;
  }
  .groups { display: grid; gap: 0.9rem 1.25rem; grid-template-columns: repeat(auto-fill, minmax(min(100%, 14rem), 1fr)); align-items: start; }
  .group { display: grid; gap: 0.35rem; min-width: 0; }
  .group h4 { margin: 0; font-size: 0.95rem; padding: 0.15rem 0.5rem; background: color-mix(in srgb, var(--surface) 85%, var(--line)); }
  ul { list-style: none; margin: 0; padding: 0 0.25rem; display: grid; gap: 0.2rem; }
  li { display: flex; align-items: center; gap: 0.5rem; min-width: 0; }
  .mk { width: 18px; display: inline-flex; flex: none; }
  .who { font-weight: 600; overflow-wrap: anywhere; }
  .to { color: var(--muted); padding-left: 0.5rem; border-left: 1px solid var(--line); overflow-wrap: anywhere; }
  .classed { color: color-mix(in srgb, var(--c) var(--class-mix), var(--cream)); }
  .gnotes { margin: 0; font-size: 0.88rem; color: var(--muted); white-space: pre-line; padding: 0 0.25rem; }
</style>
