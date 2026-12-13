<script setup lang="ts">
import { ExternalLinkIcon } from '@lucide/vue'
import { computed, ref, watch } from 'vue'
import TraceTimeline from '@/components/TraceTimeline.vue'
import { Button } from '@/components/ui/button'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { Spinner } from '@/components/ui/spinner'
import { formatTime } from '@/lib/format'
import { effortLabel } from '@/lib/modelConfig'
import { useTraceStore } from '@/stores/traces'

const props = defineProps<{ runId: string | null; liveRunId: string | null }>()
const open = defineModel<boolean>('open', { default: false })

const traces = useTraceStore()
const trace = computed(() => (props.runId ? traces.traces[props.runId] : undefined))
const failed = ref(false)

// 正在流式的运行由事件实时更新，其他运行打开时拉取完整步骤。
async function load() {
  failed.value = false
  const id = props.runId
  if (!open.value || !id || id === props.liveRunId) return
  try {
    await traces.load(id)
  } catch {
    if (id === props.runId && open.value) failed.value = true
  }
}

watch([open, () => props.runId], load, { immediate: true })
</script>

<template>
  <Sheet v-model:open="open">
    <SheetContent side="right" class="gap-0 data-[side=right]:w-full data-[side=right]:sm:max-w-xl">
      <SheetHeader class="border-b pr-14 sm:pl-6">
        <SheetTitle>运行追踪</SheetTitle>
        <SheetDescription class="flex flex-wrap items-center gap-x-2 text-xs">
          <span v-if="runId" class="font-mono">{{ runId.slice(0, 8) }}</span>
          <span v-if="trace" class="tabular-nums">{{ formatTime(trace.run.started_at) }}</span>
          <span v-if="trace?.run.config_snapshot" class="order-last w-full wrap-anywhere">
            {{ trace.run.config_snapshot.provider || '未知供应商' }} / {{ trace.run.config_snapshot.model || '未知模型' }}
            · 思考强度{{ effortLabel(trace.run.config_snapshot.thinking_effort) }}
          </span>
          <span v-if="!runId">发一条消息后，这里会实时显示每一步。</span>
          <Button v-else variant="link" size="sm" class="ml-auto" as-child>
            <RouterLink :to="`/settings/runs/${runId}`">
              运行详情 <ExternalLinkIcon data-icon="inline-end" />
            </RouterLink>
          </Button>
        </SheetDescription>
      </SheetHeader>
      <div class="min-h-0 min-w-0 flex-1 overflow-y-auto p-4 sm:p-6">
        <div v-if="failed" role="alert" class="mb-4 flex flex-wrap items-center gap-3">
          <p class="text-sm text-destructive">运行追踪加载失败</p>
          <Button type="button" variant="outline" size="sm" @click="load">重试</Button>
        </div>
        <TraceTimeline v-if="trace" :key="trace.run.id" :trace="trace" />
        <p v-else-if="runId && !failed" role="status" class="flex items-center justify-center gap-2 py-10 text-sm text-muted-foreground">
          <Spinner aria-hidden="true" /> 加载中…
        </p>
      </div>
    </SheetContent>
  </Sheet>
</template>
