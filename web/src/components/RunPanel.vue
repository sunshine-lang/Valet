<script setup lang="ts">
import { ActivityIcon, ExternalLinkIcon, Maximize2Icon, Minimize2Icon, XIcon } from '@lucide/vue'
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import TraceTimeline from '@/components/TraceTimeline.vue'
import { Button } from '@/components/ui/button'
import { Spinner } from '@/components/ui/spinner'
import { effortLabel } from '@/lib/modelConfig'
import type { Run } from '@/lib/types'
import { useTraceStore } from '@/stores/traces'

const props = withDefaults(defineProps<{
  run: Run
  number: number
  expanded?: boolean
  embedded?: boolean
  scrollTop?: number
}>(), { expanded: false, embedded: false, scrollTop: 0 })
const emit = defineEmits<{ close: []; resize: []; scroll: [top: number] }>()
const traces = useTraceStore()
const trace = computed(() => {
  const entry = traces.traces[props.run.id]
  return entry?.run.session_id === props.run.session_id ? entry : undefined
})
const config = computed(() => trace.value?.run.config_snapshot ?? props.run.config_snapshot)
const loading = ref(false)
const failed = ref(false)
const retry = ref(0)
const body = ref<HTMLElement | null>(null)
let restoring = false

// 切换轮次或收到终态后重新核对。页面状态只由当前请求更新。
watch([() => props.run.id, () => props.run.status, retry], async ([id], _, onCleanup) => {
  let current = true
  onCleanup(() => { current = false })
  loading.value = true
  failed.value = false
  try {
    await traces.load(id, props.run.session_id)
  } catch {
    if (current) failed.value = true
  } finally {
    if (current) loading.value = false
  }
}, { immediate: true })

async function restoreScroll() {
  if (!body.value || props.scrollTop <= 0) return
  restoring = true
  body.value.scrollTop = props.scrollTop
  await nextTick()
  restoring = false
}

function onScroll() {
  if (restoring) return
  emit('scroll', body.value?.scrollTop ?? 0)
}

onMounted(restoreScroll)
watch(() => [props.run.id, trace.value?.steps.length, loading.value], () => { void restoreScroll() })
</script>

<template>
  <aside id="run-panel" class="flex min-h-0 min-w-0 flex-1 flex-col bg-background" aria-label="本轮详情" :data-run-id="run.id">
    <header v-if="!embedded" class="flex h-(--workspace-header-height) shrink-0 items-center gap-1 border-b px-2">
      <h2 class="mr-auto flex min-w-0 items-center gap-2 truncate px-2 text-[13px] font-medium">
        <ActivityIcon class="size-4 shrink-0" />第 {{ number }} 轮详情
      </h2>
      <Button variant="ghost" size="icon-sm" as-child>
        <RouterLink :to="'/settings/runs/' + run.id" title="完整运行记录" aria-label="完整运行记录">
          <ExternalLinkIcon />
        </RouterLink>
      </Button>
      <Button variant="ghost" size="icon-sm" :aria-label="expanded ? '还原详情' : '放大详情'"
        :title="expanded ? '还原详情' : '放大详情'" @click="emit('resize')">
        <Minimize2Icon v-if="expanded" /><Maximize2Icon v-else />
      </Button>
      <Button variant="ghost" size="icon-sm" aria-label="关闭详情" title="关闭详情" @click="emit('close')">
        <XIcon />
      </Button>
    </header>
    <div ref="body" tabindex="0" role="region" aria-label="运行数据"
      class="min-h-0 flex-1 space-y-4 overflow-y-auto overscroll-contain p-4 outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
      @scroll="onScroll">
      <div class="space-y-2 wrap-anywhere">
        <p class="line-clamp-3 text-[13px] leading-5" :title="run.input_text">{{ run.input_text }}</p>
        <p class="text-xs leading-5 text-muted-foreground">
          {{ config?.provider || '未知供应商' }} / {{ config?.model || '模型未知' }}
          <span v-if="config?.thinking_effort"> · 思考强度{{ effortLabel(config.thinking_effort) }}</span>
          <span class="block font-mono" :title="run.id">{{ run.id.slice(0, 8) }}</span>
        </p>
      </div>
      <div v-if="failed" role="alert" class="flex flex-wrap items-center gap-2 text-sm text-destructive">
        无法更新本轮详情
        <Button variant="outline" size="sm" @click="retry++">重试</Button>
      </div>
      <p v-else-if="loading && !trace?.steps.length" role="status" class="flex items-center gap-2 text-sm text-muted-foreground">
        <Spinner />正在核对步骤…
      </p>
      <TraceTimeline v-if="trace && (trace.steps.length || (!loading && !failed))" compact :trace="trace" />
    </div>
  </aside>
</template>
