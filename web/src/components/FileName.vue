<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ name: string }>()

const file = computed(() => {
  const slash = Math.max(props.name.lastIndexOf('/'), props.name.lastIndexOf('\\'))
  const base = slash >= 0 ? props.name.slice(slash + 1) : props.name
  const dot = base.lastIndexOf('.')
  if (dot <= 0 || dot === base.length - 1) return { stem: base, ext: '' }
  return { stem: base.slice(0, dot), ext: base.slice(dot) }
})
</script>

<template>
  <span class="inline-flex min-w-0 max-w-full" :title="name">
    <span class="truncate">{{ file.stem }}</span>
    <span class="shrink-0">{{ file.ext }}</span>
  </span>
</template>
