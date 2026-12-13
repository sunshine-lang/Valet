<script setup lang="ts">
import { SidebarTrigger, useSidebar } from '@/components/ui/sidebar'

defineProps<{ title?: string; homeLabel: string }>()
const { isMobile, open } = useSidebar()
</script>

<template>
  <header
    class="flex h-(--workspace-header-height) shrink-0 items-center justify-between gap-2 px-3"
    :class="title && 'border-b'"
  >
    <div class="flex min-w-0 items-center gap-2">
      <SidebarTrigger v-if="isMobile || !open" class="-ml-1" aria-label="展开侧栏" />
      <h1 v-if="title" class="truncate text-sm font-semibold">{{ title }}</h1>
      <span v-else-if="isMobile || !open" class="truncate text-sm font-semibold">{{ homeLabel }}</span>
    </div>
    <div class="flex items-center gap-2">
      <slot name="actions" />
    </div>
  </header>
</template>
