<script setup lang="ts">
import { XIcon } from '@lucide/vue'
import { computed } from 'vue'
import { Button } from '@/components/ui/button'
import { InputGroupButton } from '@/components/ui/input-group'
import { Popover, PopoverAnchor, PopoverContent, PopoverHeader, PopoverTitle, PopoverTrigger } from '@/components/ui/popover'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { formatContextAmount } from '@/lib/format'

const props = defineProps<{
  limit: number
  parts: { key: string; label: string; tokens: number; color: string }[]
}>()

const open = defineModel<boolean>('open', { default: false })

const used = computed(() => props.parts.reduce((sum, part) => sum + part.tokens, 0))
const ratio = computed(() => (props.limit > 0 ? Math.min(1, used.value / props.limit) : 0))
const percentLabel = computed(() => {
  if (props.limit <= 0) return '0.0%'
  return `${((used.value / props.limit) * 100).toFixed(1)}%`
})
const tip = computed(
  () => `${percentLabel.value} · ${formatContextAmount(used.value)} / ${formatContextAmount(props.limit)} 上下文已使用`,
)

const radius = 8
const circumference = 2 * Math.PI * radius
const dashOffset = computed(() => circumference * (1 - ratio.value))

const rows = computed(() =>
  props.parts.map((part) => {
    const share = props.limit > 0 ? (part.tokens / props.limit) * 100 : 0
    return { ...part, share }
  }),
)
const barScale = computed(() => {
  const total = rows.value.reduce((sum, row) => sum + row.share, 0)
  return total > 100 ? 100 / total : 1
})
</script>

<template>
  <Popover v-model:open="open">
    <PopoverAnchor as="span" class="flex shrink-0">
      <Tooltip :disabled="open">
        <TooltipTrigger as-child>
          <PopoverTrigger as-child>
            <InputGroupButton size="icon-sm" aria-label="上下文用量">
              <svg viewBox="0 0 24 24" class="size-5" aria-hidden="true">
                <circle cx="12" cy="12" r="8" fill="none" stroke="currentColor" stroke-width="2.4" class="text-foreground/15" />
                <circle
                  cx="12"
                  cy="12"
                  r="8"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="2.4"
                  stroke-linecap="round"
                  :stroke-dasharray="circumference"
                  :stroke-dashoffset="dashOffset"
                  transform="rotate(-90 12 12)"
                />
              </svg>
            </InputGroupButton>
          </PopoverTrigger>
        </TooltipTrigger>
        <TooltipContent side="top" :collision-padding="12">{{ tip }}</TooltipContent>
      </Tooltip>
    </PopoverAnchor>
    <PopoverContent
      side="top"
      :collision-padding="12"
      class="max-h-(--reka-popover-content-available-height) gap-3 overflow-y-auto"
      aria-label="上下文用量"
    >
      <PopoverHeader class="flex-row items-center justify-between">
        <PopoverTitle>上下文用量</PopoverTitle>
        <Button type="button" variant="ghost" size="icon-xs" aria-label="关闭上下文用量" @click="open = false">
          <XIcon />
        </Button>
      </PopoverHeader>
      <div class="flex flex-wrap items-baseline gap-2">
        <span class="text-xl font-semibold tracking-tight tabular-nums">{{ percentLabel }}</span>
        <span class="text-xs tabular-nums text-muted-foreground">
          已使用 {{ formatContextAmount(used) }} / {{ formatContextAmount(limit) }}
        </span>
      </div>
      <div class="flex h-2 shrink-0 overflow-hidden rounded-full bg-muted" aria-hidden="true">
        <div
          v-for="row in rows"
          :key="row.key"
          :class="row.color"
          :style="{ width: `${row.share * barScale}%` }"
        />
      </div>
      <ul class="flex flex-col gap-2">
        <li v-for="row in rows" :key="row.key" class="flex items-center gap-2">
          <span :class="['size-2 shrink-0 rounded-full', row.color]" />
          <span>{{ row.label }}</span>
          <span class="ml-auto tabular-nums text-muted-foreground">{{ row.share.toFixed(1) }}%</span>
        </li>
      </ul>
    </PopoverContent>
  </Popover>
</template>
