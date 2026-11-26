<script setup>
defineProps({ hits: { type: Array, required: true } })
</script>
<template>
  <div v-if="hits.length" class="references">
    <article v-for="(hit, i) in hits" :id="'reference-' + (i + 1)" :key="hit.version + '/' + hit.ordinal">
      <span class="reference-number">[{{ i + 1 }}]</span>
      <div><strong>{{ hit.source }}</strong>
        <small>版本 {{ hit.version.slice(0, 8) }} · 片段 {{ hit.ordinal }} · 相似度 {{ hit.score.toFixed(3) }}</small>
        <p>{{ hit.text }}</p></div>
    </article>
  </div>
</template>
