<script lang="ts">
  import { MARKERS } from '$lib/assignments';

  // One in-game raid target marker, drawn the way the API's sheet picture draws it, so the page and the picture
  // /postassigns posts look alike. Named for screen readers; nothing for an unknown id.
  let { marker, size = 18 }: { marker: string; size?: number } = $props();
  const name = $derived(MARKERS.find((m) => m.id === marker)?.name ?? '');
  const star = Array.from({ length: 10 }, (_, i) => {
    const a = -Math.PI / 2 + (i * Math.PI) / 5;
    const r = i % 2 === 0 ? 9 : 4;
    return `${(10 + r * Math.cos(a)).toFixed(2)},${(10 + r * Math.sin(a)).toFixed(2)}`;
  }).join(' ');
</script>

{#if name}
  <svg class="marker" width={size} height={size} viewBox="0 0 20 20" role="img" aria-label={name}>
    <title>{name}</title>
    {#if marker === 'star'}
      <polygon points={star} fill="#ffdc28" />
    {:else if marker === 'circle'}
      <circle cx="10" cy="10" r="8" fill="#ff8c14" />
    {:else if marker === 'diamond'}
      <polygon points="10,1 19,10 10,19 1,10" fill="#c846e6" />
    {:else if marker === 'triangle'}
      <polygon points="10,2 19,18 1,18" fill="#3cc83c" />
    {:else if marker === 'moon'}
      <mask id="moon-cut-{size}"><rect width="20" height="20" fill="white" /><circle cx="15" cy="7" r="8" fill="black" /></mask>
      <circle cx="10" cy="10" r="8" fill="#c8d7eb" mask="url(#moon-cut-{size})" />
    {:else if marker === 'square'}
      <rect x="2" y="2" width="16" height="16" fill="#288cff" />
    {:else if marker === 'cross'}
      <path d="M3 3 L17 17 M17 3 L3 17" stroke="#e62828" stroke-width="4" stroke-linecap="round" />
    {:else}
      <path d="M10 1 a8 7.5 0 0 1 8 7.5 c0 2.6 -1.2 4.3 -3 5.3 V18 H5 v-4.2 C3.2 12.8 2 11.1 2 8.5 A8 7.5 0 0 1 10 1 z" fill="#f0f0f0" />
      <circle cx="6.8" cy="9" r="2" fill="#120f33" />
      <circle cx="13.2" cy="9" r="2" fill="#120f33" />
    {/if}
  </svg>
{/if}

<style>
  .marker { flex: none; vertical-align: middle; }
</style>
