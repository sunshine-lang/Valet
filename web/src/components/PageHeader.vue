<script setup lang="ts">
import { SidebarTrigger } from '@/components/ui/sidebar'

defineProps<{ title: string; subtitle?: string }>()
</script>

<template>
  <header class="flex h-14 shrink-0 items-center justify-between gap-3 border-b px-4 sm:px-6">
    <div class="flex min-w-0 items-center gap-2">
      <SidebarTrigger class="-ml-1 md:hidden" aria-label="打开导航" />
      <h1 class="truncate text-base font-semibold tracking-tight">{{ title }}</h1>
      <span v-if="subtitle" class="truncate text-xs text-muted-foreground">{{ subtitle }}</span>
    </div>
    <div class="flex items-center gap-2">
      <slot name="actions" />
    </div>
  </header>
</template>
