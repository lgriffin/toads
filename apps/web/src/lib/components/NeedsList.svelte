<script lang="ts">
  import type { RecruitmentNeed } from '$lib/community';
  import { raidNight } from '$lib/nights';

  let { needs }: { needs: RecruitmentNeed[] } = $props();
  const ORDER = { high: 0, medium: 1, low: 2 } as const;
  const sorted = $derived([...needs].sort((a, b) => ORDER[a.priority] - ORDER[b.priority]));
</script>

<ul class="needs">
  {#each sorted as n (`${n.className} ${n.spec} ${n.raidDays.join()}`)}
    <li>
      <span
        ><strong>{n.spec ? `${n.spec} ${n.className}` : `${n.className}, any spec`}</strong>{#if n.secondarySpec}<span
            class="muted"> with {n.secondarySpec} dual spec</span
          >{/if}
        <span class="muted">{n.role ?? 'Any role'}</span></span
      >
      <span class="right">
        <span class="muted small">{n.raidDays.length ? n.raidDays.map((d) => raidNight(d)?.name ?? d).join(' & ') : 'Any night'}</span>
        <span class="pill prio-{n.priority}">{n.priority} priority</span>
      </span>
    </li>
  {/each}
</ul>

<style>
  .needs { list-style: none; margin: 0; padding: 0; }
  li {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    gap: 0.25rem 0.75rem;
    padding: 0.5rem 0;
    border-bottom: 1px solid var(--line);
  }
  .right { display: flex; flex-wrap: wrap; gap: 0.5rem; align-items: center; }
  .small { font-size: 0.8rem; }
  .prio-high { background: var(--accent); color: var(--on-accent); }
  .prio-medium { background: var(--warn-bg); color: var(--warn); }
</style>
