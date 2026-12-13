<script setup lang="ts">
import { WrenchIcon } from '@lucide/vue'
import { computed } from 'vue'
import JsonBlock from '@/components/JsonBlock.vue'
import { Spinner } from '@/components/ui/spinner'
import {
  TraceCollapsible,
  TraceCollapsibleContent,
  TraceCollapsibleTrigger,
  TraceDescription,
  TraceIcon,
  TraceLine,
  TraceTitle,
} from '@/components/ui/trace'
import { parseJson } from '@/lib/format'
import type { Message, ToolCall } from '@/lib/types'

const props = defineProps<{ call: ToolCall; result?: Message; awaiting?: boolean; live?: boolean }>()

const parsedResult = computed(() => (props.result ? parseJson(props.result.content) : null))

const status = computed(() => {
  if (props.awaiting) return 'pending'
  if (!props.result) return props.live ? 'running' : 'cancelled'
  const r = parsedResult.value as Record<string, unknown> | null
  if (r && typeof r === 'object' && 'error' in r) {
    if (r.error === 'write_unconfirmed') return 'uncertain'
    if (r.error === 'dependency_failed' || r.error === 'skipped') return 'skipped'
    if (r.error === 'timeout') return 'timeout'
    if (r.error === 'blocked') return 'blocked'
    if (r.error === 'rejected_by_user') return 'rejected'
    if (r.error === 'interrupted') return 'cancelled'
    return 'error'
  }
  if (r?.reused === true && ['write_file', 'str_replace'].includes(props.call.name)) return 'reused'
  if (r && typeof r === 'object' && typeof r.process_id === 'string') {
    if (r.status === 'running') return 'background'
    if (r.status === 'timed_out') return 'timeout'
    if (r.status === 'terminated') return 'cancelled'
    if (typeof r.exit_code === 'number' && r.exit_code !== 0) return 'error'
  }
  return 'ok'
})

const STATUS_LABELS: Record<string, string> = {
  running: '进行中',
  background: '已转后台',
  pending: '待确认',
  ok: '完成',
  reused: '已复用',
  uncertain: '待核对',
  skipped: '已跳过',
  error: '失败',
  timeout: '超时',
  blocked: '已拦截',
  cancelled: '已取消',
  rejected: '已拒绝',
}

const lineStatus = computed(() => {
  if (status.value === 'running') return 'running'
  if (status.value === 'pending') return 'pending'
  if (['error', 'timeout', 'blocked'].includes(status.value)) return 'error'
  return undefined
})

const errorMessage = computed(() => {
  const r = parsedResult.value as Record<string, unknown> | null
  if (r && typeof r.process_id === 'string') {
    if (r.status === 'timed_out') return '命令已达到时间上限'
    if (typeof r.exit_code === 'number' && r.exit_code !== 0 && r.status === 'completed') {
      return `命令退出码 ${r.exit_code}`
    }
  }
  return r && typeof r === 'object' && typeof r.message === 'string' && 'error' in r ? r.message : ''
})
</script>

<template>
  <TraceCollapsible>
    <TraceCollapsibleTrigger>
      <TraceLine :status="lineStatus">
        <TraceIcon>
          <Spinner v-if="status === 'running'" />
          <WrenchIcon v-else />
        </TraceIcon>
        <TraceTitle :title="call.name">{{ call.name }}</TraceTitle>
        <TraceDescription :class="lineStatus === 'error' && 'text-destructive'">
          {{ STATUS_LABELS[status] }}
        </TraceDescription>
      </TraceLine>
    </TraceCollapsibleTrigger>
    <p
      v-if="errorMessage"
      class="mt-1 pl-6 text-xs wrap-anywhere"
      :class="lineStatus === 'error' ? 'text-destructive' : 'text-muted-foreground'"
    >
      {{ errorMessage }}
    </p>
    <TraceCollapsibleContent class="space-y-3 text-foreground">
      <div class="space-y-1.5">
        <h4 class="text-xs font-medium text-muted-foreground">参数</h4>
        <JsonBlock :value="call.arguments" />
      </div>
      <div v-if="result" class="space-y-1.5">
        <h4 class="text-xs font-medium text-muted-foreground">结果</h4>
        <JsonBlock :value="result.content" />
      </div>
    </TraceCollapsibleContent>
  </TraceCollapsible>
</template>
