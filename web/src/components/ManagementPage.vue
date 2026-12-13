<script setup lang="ts">
import { SidebarTrigger } from '@/components/ui/sidebar'
import { cn } from '@/lib/utils'

defineProps<{ title: string; wide?: boolean }>()
</script>

<template>
  <div class="min-h-0 min-w-0 flex-1 overflow-y-auto">
    <div
      :class="cn(
        'mx-auto flex w-full min-w-0 flex-col gap-6 px-4 pt-5 pb-10 sm:px-8 sm:pt-10',
        wide ? 'max-w-screen-2xl' : 'max-w-[59rem]',
      )"
    >
      <header class="flex min-h-9 flex-wrap items-center justify-between gap-3">
        <div class="flex min-w-0 items-center gap-2">
          <SidebarTrigger class="-ml-1 md:hidden" aria-label="打开导航" />
          <h1 class="text-xl font-semibold tracking-tight sm:text-2xl">{{ title }}</h1>
        </div>
        <div v-if="$slots.actions" class="flex flex-wrap items-center gap-2">
          <slot name="actions" />
        </div>
      </header>
      <slot />
    </div>
  </div>
</template>
