<script setup lang="ts">
import { Label } from '@/components/ui/label'

defineProps<{ control: string; label: string; hint?: string }>()
</script>

<template>
  <div class="grid min-w-0 items-center gap-3 p-4 sm:grid-cols-[2fr_3fr] sm:gap-6 sm:p-6">
    <div class="min-w-0 space-y-1.5">
      <Label :for="control" class="leading-5">{{ label }}</Label>
      <p v-if="hint" class="text-xs leading-5 text-muted-foreground wrap-anywhere">{{ hint }}</p>
    </div>
    <div class="min-w-0 space-y-2">
      <slot />
    </div>
  </div>
</template>
