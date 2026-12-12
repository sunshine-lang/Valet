<script setup lang="ts">
import { CheckIcon, CircleAlertIcon, CircleSlashIcon, ShieldQuestionIcon } from '@lucide/vue'
import { computed, ref, watch } from 'vue'
import { Spinner } from '@/components/ui/spinner'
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
import { formatDuration, formatElapsed } from '@/lib/format'

const props = defineProps<{
  working: boolean
  hasBody: boolean
  toolCalls: number
  status?: string | null
  startedAt?: string | null
  endedAt?: string | null
  durationMs?: number | null
}>()

const active = computed(() => props.working || props.status === 'running' || props.status === 'awaiting_confirmation')
const manualOpen = ref<boolean>()
const open = computed(() => manualOpen.value ?? (active.value || props.status === 'failed'))
const now = ref(Date.now())

watch(active, (running, _, onCleanup) => {
  if (!running) return
  now.value = Date.now()
  const timer = setInterval(() => {
    now.value = Date.now()
  }, 1000)
  onCleanup(() => clearInterval(timer))
}, { immediate: true })

const elapsedMs = computed(() => {
  if (!active.value && props.durationMs != null) return props.durationMs
  if (!props.startedAt) return null
  const end = active.value ? now.value : Date.parse(props.endedAt ?? '')
  const duration = end - Date.parse(props.startedAt)
  return Number.isFinite(duration) ? Math.max(0, duration) : null
})

const headline = computed(() => {
  if (props.status === 'awaiting_confirmation') return '等待确认'
  if (active.value) return '执行中'
  if (props.status === 'failed') return '执行失败'
  if (props.status === 'cancelled') return '已取消'
  return '已完成'
})

const lineStatus = computed(() => {
  if (props.status === 'failed') return 'error'
  if (active.value && props.status !== 'awaiting_confirmation') return 'running'
  return undefined
})
</script>

<template>
  <TraceCollapsible :open="open" @update:open="manualOpen = $event">
    <component :is="hasBody ? TraceCollapsibleTrigger : 'div'">
      <TraceLine :status="lineStatus">
        <TraceIcon>
          <ShieldQuestionIcon v-if="status === 'awaiting_confirmation'" />
          <Spinner v-else-if="active" />
          <CircleAlertIcon v-else-if="status === 'failed'" />
          <CircleSlashIcon v-else-if="status === 'cancelled'" />
          <CheckIcon v-else />
        </TraceIcon>
        <TraceTitle>{{ headline }}</TraceTitle>
        <TraceDescription v-if="toolCalls">{{ toolCalls }} 次工具调用</TraceDescription>
        <TraceDescription v-if="elapsedMs != null">
          {{ !active && elapsedMs < 1000 ? formatDuration(elapsedMs) : formatElapsed(elapsedMs) }}
        </TraceDescription>
      </TraceLine>
    </component>
    <TraceCollapsibleContent v-if="hasBody">
      <Trace>
        <slot />
      </Trace>
    </TraceCollapsibleContent>
  </TraceCollapsible>
</template>
