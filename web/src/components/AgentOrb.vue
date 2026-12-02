<script setup lang="ts">
import { cn } from '@/lib/utils'

const props = withDefaults(defineProps<{ size?: 'sm' | 'md' | 'lg'; active?: boolean; letter?: string }>(), {
  size: 'lg',
  active: false,
  letter: 'V',
})

const sizeClass = { sm: 'size-8 text-[12px]', md: 'size-10 text-[13px]', lg: 'size-12 text-[15px]' }
</script>

<template>
  <div
    :class="cn(
      'flex shrink-0 items-center justify-center rounded-full bg-foreground font-semibold text-background',
      sizeClass[props.size],
      props.active && 'ring-2 ring-foreground/25 ring-offset-2 ring-offset-background',
    )"
    aria-hidden="true"
  >
    {{ props.letter.slice(0, 1) }}
  </div>
</template>
