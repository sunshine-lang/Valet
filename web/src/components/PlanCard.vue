<script setup lang="ts">
import { Button } from '@/components/ui/button'

defineProps<{ disabled?: boolean }>()
const steps = defineModel<string>({ required: true })
const emit = defineEmits<{ confirm: []; cancel: [] }>()
</script>

<template>
  <div class="rounded-xl border bg-background p-4">
    <div class="text-[13px] font-semibold">执行计划</div>
    <p class="mt-0.5 text-xs text-muted-foreground">可以改。确认后才会按这些步骤改文件。</p>
    <textarea
      v-model="steps"
      rows="5"
      class="mt-3 w-full resize-y rounded-lg border bg-background px-3 py-2 text-[13px] leading-6 outline-none focus-visible:ring-2 focus-visible:ring-ring/40"
      aria-label="执行计划"
    />
    <div class="mt-3 flex flex-wrap gap-2">
      <Button size="sm" class="rounded-lg" :disabled="disabled" @click="emit('confirm')">开始执行</Button>
      <Button size="sm" variant="outline" class="rounded-lg" :disabled="disabled" @click="emit('cancel')">留在计划里</Button>
    </div>
  </div>
</template>
