<script setup lang="ts">
import { cn } from '@/lib/utils'

const props = withDefaults(defineProps<{ active?: boolean; letter?: string }>(), {
  active: false,
  letter: 'V',
})
</script>

<template>
  <div
    :class="cn(
      'flex shrink-0 items-center justify-center rounded-full bg-foreground font-semibold text-background',
      'size-8 text-[12px]',
      props.active && 'ring-2 ring-foreground/25 ring-offset-2 ring-offset-background',
    )"
    aria-hidden="true"
  >
    {{ props.letter.slice(0, 1) }}
  </div>
</template>
