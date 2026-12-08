<script setup lang="ts">
import { ChevronRightIcon, FilePenLineIcon, FileTextIcon, GlobeIcon, LoaderCircleIcon, WrenchIcon } from '@lucide/vue'
import { computed, ref } from 'vue'
import JsonBlock from '@/components/JsonBlock.vue'
import { Card, CardContent } from '@/components/ui/card'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { parseJson } from '@/lib/format'
import type { StepStatus, ToolCall } from '@/lib/types'
import { cn } from '@/lib/utils'

const props = defineProps<{ call: ToolCall; result?: { content: string }; stepStatus?: StepStatus; awaiting?: boolean; live?: boolean }>()
const open = ref(false)

const actions: Record<string, string> = {
  read_file: '查看文件', write_file: '写入文件', edit_file: '修改文件', str_replace: '修改文件',
  ls: '查看目录', glob: '查找文件', grep: '搜索文件内容', web_fetch: '读取网页', web_search: '联网搜索',
}
const args = computed(() => parseJson(props.call.arguments))
const target = computed(() => {
  if (!args.value || typeof args.value !== 'object') return ''
  const a = args.value as Record<string, unknown>
  const value = props.call.name === 'web_search' ? a.query : a.file_path ?? a.path ?? a.url ?? a.pattern
  if (typeof value === 'string' && value) {
    if (/^https?:\/\//i.test(value)) {
      try {
        const url = new URL(value)
        return url.host + (url.pathname === '/' ? '' : url.pathname)
      } catch { return value }
    }
    return value
  }
  return ''
})
const icon = computed(() => {
  if (['write_file', 'edit_file', 'str_replace'].includes(props.call.name)) return FilePenLineIcon
  if (props.call.name === 'read_file') return FileTextIcon
  if (['web_fetch', 'web_search'].includes(props.call.name)) return GlobeIcon
  return WrenchIcon
})

const parsedResult = computed(() => (props.result ? parseJson(props.result.content) : null))

const status = computed(() => {
  if (props.awaiting) return 'pending'
  if (props.stepStatus && ['error', 'rejected', 'cancelled', 'timeout', 'blocked'].includes(props.stepStatus)) return props.stepStatus
  if (!props.result) return props.live ? 'running' : 'cancelled'
  const r = parsedResult.value as Record<string, unknown> | null
  if (r && typeof r === 'object' && 'error' in r) {
    if (r.error === 'timeout') return 'timeout'
    if (r.error === 'blocked') return 'blocked'
    if (r.error === 'rejected_by_user') return 'rejected'
    if (r.error === 'interrupted') return 'cancelled'
    return 'error'
  }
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
  error: '失败',
  timeout: '超时',
  blocked: '已拦截',
  cancelled: '已取消',
  rejected: '已拒绝',
}

const statusLabel = computed(() => STATUS_LABELS[status.value] ?? status.value)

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
  <Collapsible v-model:open="open">
    <Card size="sm" class="gap-0 py-1 shadow-none">
      <CollapsibleTrigger
        class="inline-flex max-w-full items-center gap-1.5 px-3 py-0.5 text-left text-[12px] text-muted-foreground/80 transition-colors hover:text-muted-foreground"
      >
        <LoaderCircleIcon v-if="status === 'running'" class="size-3 shrink-0 animate-spin" />
        <component :is="icon" v-else class="size-3 shrink-0" />
        <span class="shrink-0">{{ actions[call.name] ?? call.name }}</span>
        <span v-if="target" class="truncate text-foreground/80" :title="target">{{ target }}</span>
        <span>·</span>
        <span>{{ statusLabel }}</span>
        <ChevronRightIcon :class="cn('size-3 shrink-0 transition-transform', open && 'rotate-90')" />
        <span v-if="errorMessage" class="min-w-0 truncate">{{ errorMessage }}</span>
      </CollapsibleTrigger>
      <CollapsibleContent>
        <CardContent class="space-y-2 pt-1.5">
          <div>
            <div class="mb-1 text-[11px] font-medium text-muted-foreground">参数 · {{ call.name }}</div>
            <JsonBlock :value="call.arguments" />
          </div>
          <div v-if="result">
            <div class="mb-1 text-[11px] font-medium text-muted-foreground">结果</div>
            <JsonBlock :value="result.content" />
          </div>
        </CardContent>
      </CollapsibleContent>
    </Card>
  </Collapsible>
</template>
