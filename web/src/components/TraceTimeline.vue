<script setup lang="ts">
import { ShieldIcon, SparklesIcon, WrenchIcon } from '@lucide/vue'
import { computed, ref, watch } from 'vue'
import JsonBlock from '@/components/JsonBlock.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import {
  Trace,
  TraceCollapsible,
  TraceCollapsibleContent,
  TraceCollapsibleTrigger,
  TraceDescription,
  TraceIcon,
  TraceLine,
  TraceTitle,
} from '@/components/ui/trace'
import { formatRunCost, formatDuration, formatTokens, STOP_REASON_LABELS } from '@/lib/format'
import { stepSummary } from '@/lib/chatTurns'
import type { Step } from '@/lib/types'
import type { RunTrace } from '@/stores/traces'

const props = defineProps<{ trace: RunTrace; compact?: boolean }>()

const TYPE_META = {
  llm_call: { label: '模型调用', icon: SparklesIcon, bar: 'bg-chart-2' },
  tool_call: { label: '工具调用', icon: WrenchIcon, bar: 'bg-chart-3' },
  guardrail: { label: '护栏', icon: ShieldIcon, bar: 'bg-chart-1' },
} as const

const GUARDRAIL_LABELS: Record<string, string> = {
  confirmation_required: '用户确认',
  tool_blocked: '工具被拦截',
  max_steps: '达到最大步数',
  consecutive_failures: '连续失败熔断',
  run_timeout: '运行时间到上限',
}

const run = computed(() => props.trace.run)
const incompleteSteps = computed(() => props.trace.steps.filter(step =>
  ['error', 'blocked', 'timeout', 'rejected', 'cancelled'].includes(step.status),
).length)
const summaries = computed(() => new Map(
  props.compact ? props.trace.steps.map(step => [step.id, stepSummary(step)] as const) : [],
))
const live = computed(() => run.value.status === 'running' || run.value.status === 'awaiting_confirmation')
const now = ref(Date.now())

watch(live, (running, _, onCleanup) => {
  if (!running) return
  now.value = Date.now()
  const timer = setInterval(() => {
    now.value = Date.now()
  }, 250)
  onCleanup(() => clearInterval(timer))
}, { immediate: true })

const startMs = computed(() => Date.parse(run.value.started_at))
const totalMs = computed(() => {
  if (live.value) return Math.max(0, now.value - startMs.value)
  if (run.value.duration_ms != null) return run.value.duration_ms
  if (run.value.ended_at) return Math.max(0, Date.parse(run.value.ended_at) - startMs.value)
  return null
})

function stepDuration(step: Step) {
  if (step.duration_ms != null) return step.duration_ms
  const start = Date.parse(step.started_at)
  if (step.ended_at) return Math.max(0, Date.parse(step.ended_at) - start)
  if (totalMs.value == null) return null
  return Math.max(0, startMs.value + totalMs.value - start)
}

function bar(step: Step) {
  const scale = 100 / Math.max(totalMs.value ?? 0, 1)
  const offset = Math.max(0, Date.parse(step.started_at) - startMs.value)
  const width = (stepDuration(step) ?? 0) * scale
  return { left: `min(${offset * scale}%, calc(100% - 3px))`, width: `max(${width}%, 3px)` }
}

function title(step: Step) {
  if (step.type === 'guardrail') return GUARDRAIL_LABELS[step.name] ?? step.name
  if (props.compact) {
    if (step.type === 'llm_call') return '模型调用'
    const path = (step.input as { path?: unknown } | null)?.path
    if (typeof path === 'string') {
      const file = path.split(/[\\/]/).at(-1) || path
      if (step.name === 'read_file') return '读取 ' + file
      if (step.name === 'write_file') return '写入 ' + file
      if (step.name === 'str_replace') return '编辑 ' + file
    }
  }
  return step.name
}

const stats = computed(() => [
  { label: '耗时', value: formatDuration(totalMs.value) },
  { label: '模型调用', value: String(run.value.llm_calls) },
  { label: '工具调用', value: String(run.value.tool_calls) },
  { label: 'Token 入 / 出', value: `${formatTokens(run.value.input_tokens)} / ${formatTokens(run.value.output_tokens)}` },
  { label: '费用估算', value: formatRunCost(run.value.cost_cny, props.trace.steps) },
])
</script>

<template>
  <div class="@container/trace flex min-w-0 flex-col gap-4 wrap-anywhere">
    <div class="flex flex-wrap items-center gap-2">
      <span v-if="run.status === 'completed' && incompleteSteps" class="text-xs text-(--workspace-warning)">
        运行已结束，{{ incompleteSteps }} 个步骤未成功
      </span>
      <template v-else>
        <StatusBadge :status="run.status" />
        <span v-if="run.stop_reason && run.stop_reason !== 'final_answer'" class="text-xs text-muted-foreground">
          {{ STOP_REASON_LABELS[run.stop_reason] ?? run.stop_reason }}
        </span>
      </template>
      <span v-if="run.error" class="basis-full text-sm text-destructive">{{ run.error }}</span>
    </div>

    <dl :class="compact ? 'order-last grid gap-2 border-t pt-4' : 'grid grid-cols-2 gap-4 border-b pb-5 @lg/trace:grid-cols-[1fr_1fr_1fr_1.5fr_1fr]'">
      <div v-for="stat in stats" :key="stat.label" :class="compact ? 'flex items-baseline justify-between gap-3' : 'space-y-1'">
        <dt class="text-xs text-muted-foreground">{{ stat.label }}</dt>
        <dd class="text-sm font-medium tabular-nums">{{ stat.value }}</dd>
      </div>
    </dl>

    <Trace v-if="trace.steps.length" :class="compact ? 'gap-1 border-t pt-3' : 'gap-5'" role="list" aria-label="运行步骤">
      <TraceCollapsible v-for="step in trace.steps" :key="step.id" :data-step-id="step.id" role="listitem">
        <TraceCollapsibleTrigger class="w-full" :class="compact && 'rounded-lg px-2 py-2.5 hover:bg-muted aria-expanded:bg-muted'">
          <span class="min-w-0 flex-1 space-y-2">
            <TraceLine class="w-full" :status="step.status === 'running' ? 'running' : undefined">
              <TraceIcon><component :is="TYPE_META[step.type].icon" /></TraceIcon>
              <TraceTitle class="flex-1 text-foreground" :title="title(step)">{{ title(step) }}</TraceTitle>
              <StatusBadge :status="step.status" />
              <TraceDescription class="text-xs text-muted-foreground">{{ formatDuration(stepDuration(step)) }}</TraceDescription>
            </TraceLine>
            <span v-if="!compact" class="ml-6 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
              <span>{{ TYPE_META[step.type].label }}</span>
              <span v-if="step.input_tokens != null" class="tabular-nums">
                {{ formatTokens(step.input_tokens) }} → {{ formatTokens(step.output_tokens) }} tokens
              </span>
            </span>
            <span v-if="!compact" class="relative ml-6 block h-1 overflow-hidden rounded-full bg-muted" aria-hidden="true">
              <span
                class="absolute inset-y-0 rounded-full"
                :class="[TYPE_META[step.type].bar, { 'motion-safe:animate-pulse': step.status === 'running' }]"
                :style="bar(step)"
              />
            </span>
          </span>
        </TraceCollapsibleTrigger>
        <TraceCollapsibleContent class="space-y-3 text-foreground" :class="compact && 'py-2'">
          <p v-if="step.error" class="text-sm text-destructive">{{ step.error }}</p>
          <Tabs :default-value="summaries.get(step.id)?.length ? 'summary' : 'input'">
            <TabsList aria-label="步骤数据">
              <TabsTrigger v-if="summaries.get(step.id)?.length" value="summary">摘要</TabsTrigger>
              <TabsTrigger value="input">输入</TabsTrigger>
              <TabsTrigger value="output">输出</TabsTrigger>
              <TabsTrigger value="attributes">属性</TabsTrigger>
            </TabsList>
            <TabsContent v-if="summaries.get(step.id)?.length" value="summary">
              <dl class="grid gap-3 rounded-xl border px-3.5 py-3 text-[13px] leading-relaxed">
                <div v-for="line in summaries.get(step.id)" :key="line.label" class="min-w-0">
                  <dt class="mb-1 text-xs text-muted-foreground">{{ line.label }}</dt>
                  <dd class="whitespace-pre-wrap wrap-anywhere">{{ line.text }}</dd>
                </div>
              </dl>
            </TabsContent>
            <TabsContent value="input"><JsonBlock :value="step.input" /></TabsContent>
            <TabsContent value="output"><JsonBlock :value="step.output" /></TabsContent>
            <TabsContent value="attributes">
              <JsonBlock :value="{ ...step.attributes, cost_cny: step.cost_cny, seq: step.seq }" />
            </TabsContent>
          </Tabs>
        </TraceCollapsibleContent>
      </TraceCollapsible>
    </Trace>
    <p v-else class="py-4 text-center text-sm text-muted-foreground">还没有步骤</p>
  </div>
</template>
