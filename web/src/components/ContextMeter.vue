<script setup lang="ts">
import { XIcon } from '@lucide/vue'
import { computed } from 'vue'
import { Button } from '@/components/ui/button'
import { HoverCard, HoverCardContent, HoverCardTrigger } from '@/components/ui/hover-card'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Progress } from '@/components/ui/progress'
import { formatContextAmount } from '@/lib/format'

const props = defineProps<{
  limit: number
  parts: { key: string; label: string; tokens: number; dot: string; bar: string }[]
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
const usedPercent = computed(() => (props.limit > 0 ? Math.min(100, (used.value / props.limit) * 100) : 0))
</script>

<template>
  <Popover v-model:open="open">
    <HoverCard :open-delay="0" :close-delay="0" v-bind="open ? { open: false } : {}">
      <HoverCardTrigger as-child>
        <PopoverTrigger as-child>
          <button
            type="button"
            class="flex size-8 items-center justify-center rounded-full text-muted-foreground hover:text-foreground"
            aria-label="上下文用量"
          >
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
                class="text-foreground/70"
                :stroke-dasharray="circumference"
                :stroke-dashoffset="dashOffset"
                transform="rotate(-90 12 12)"
              />
            </svg>
          </button>
        </PopoverTrigger>
      </HoverCardTrigger>
      <HoverCardContent v-if="!open" side="top" class="w-auto bg-slate-700 px-2.5 py-1.5 text-[12px] whitespace-nowrap text-white">
        {{ tip }}
      </HoverCardContent>
    </HoverCard>
    <PopoverContent side="top" align="end" class="w-72 p-4">
      <div class="flex items-center justify-between">
        <span class="text-[14px] font-medium">上下文用量</span>
        <Button type="button" variant="ghost" size="icon-sm" title="关闭" @click="open = false">
          <XIcon class="size-4" />
        </Button>
      </div>
      <div class="mt-3 flex items-baseline gap-2">
        <span class="text-[28px] leading-none font-semibold tracking-tight tabular-nums">{{ percentLabel }}</span>
        <span class="text-[13px] text-muted-foreground">已使用 {{ formatContextAmount(used) }}/ {{ formatContextAmount(limit) }}</span>
      </div>
      <Progress
        :model-value="usedPercent"
        class="mt-3 h-2 bg-sky-100 dark:bg-sky-950/50 [&_[data-slot=progress-indicator]]:bg-foreground"
      />
      <ul class="mt-3 space-y-2">
        <li v-for="row in rows" :key="row.key" class="flex items-center text-[13px]">
          <span :class="['size-2 shrink-0 rounded-full', row.dot]" />
          <span class="ml-2">{{ row.label }}</span>
          <span class="ml-auto tabular-nums text-muted-foreground">{{ row.share.toFixed(1) }}%</span>
        </li>
      </ul>
    </PopoverContent>
  </Popover>
</template>
