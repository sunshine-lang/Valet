<script setup lang="ts">
import { ArrowLeftIcon, MessageSquareIcon } from '@lucide/vue'
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import ManagementPage from '@/components/ManagementPage.vue'
import TraceTimeline from '@/components/TraceTimeline.vue'
import { Button } from '@/components/ui/button'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { formatTime } from '@/lib/format'
import { effortLabel } from '@/lib/modelConfig'
import { useTraceStore } from '@/stores/traces'

const route = useRoute()
const traces = useTraceStore()
const error = ref('')

const runId = computed(() => route.params.id as string)
const trace = computed(() => traces.traces[runId.value])
const snapshot = computed(() => trace.value?.run.config_snapshot)

watch(
  runId,
  async (id) => {
    error.value = ''
    try {
      await traces.load(id)
    } catch {
      if (runId.value === id) error.value = '运行不存在或加载失败'
    }
  },
  { immediate: true },
)
</script>

<template>
  <ManagementPage title="运行详情">
    <template #actions>
      <Button variant="ghost" as-child>
        <RouterLink to="/settings/runs"><ArrowLeftIcon />运行记录</RouterLink>
      </Button>
      <Button v-if="trace" variant="outline" as-child>
        <RouterLink :to="`/c/${trace.run.session_id}`"><MessageSquareIcon />打开对话</RouterLink>
      </Button>
    </template>

    <p v-if="error" role="alert" class="text-sm text-destructive">{{ error }}</p>
    <p v-else-if="!trace" role="status" class="text-sm text-muted-foreground">加载中…</p>
    <template v-else>
      <section class="space-y-2 rounded-xl border p-4 wrap-anywhere sm:p-6">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h2 class="text-sm font-medium">用户输入</h2>
          <p class="text-xs text-muted-foreground">{{ formatTime(trace.run.started_at) }}</p>
        </div>
        <p class="text-sm leading-6 whitespace-pre-wrap">{{ trace.run.input_text }}</p>
        <p class="font-mono text-xs text-muted-foreground">{{ trace.run.id }}</p>
      </section>

      <TraceTimeline :key="runId" :trace="trace" class="min-w-0 wrap-anywhere max-sm:[&>.grid]:grid-cols-2" />

      <section v-if="snapshot" class="min-w-0 rounded-xl border p-4 wrap-anywhere sm:p-6">
        <h2 class="text-sm font-semibold">配置快照</h2>
        <p class="mt-1 text-xs text-muted-foreground">这次运行开始时生效的配置，不含 API Key</p>
        <dl class="mt-4 grid grid-cols-2 gap-x-6 gap-y-3 text-sm sm:grid-cols-3">
          <div><dt class="text-xs text-muted-foreground">模型</dt><dd class="font-mono">{{ snapshot.model }}</dd></div>
          <div><dt class="text-xs text-muted-foreground">供应商</dt><dd>{{ snapshot.provider || '未知' }}</dd></div>
          <div><dt class="text-xs text-muted-foreground">思考强度</dt><dd>{{ effortLabel(snapshot.thinking_effort) }}</dd></div>
          <div><dt class="text-xs text-muted-foreground">温度</dt><dd class="font-mono">{{ snapshot.temperature }}</dd></div>
          <div><dt class="text-xs text-muted-foreground">最大步数</dt><dd class="font-mono">{{ snapshot.max_steps }}</dd></div>
          <div><dt class="text-xs text-muted-foreground">运行上限</dt><dd class="font-mono">{{ snapshot.run_timeout_s }} 秒</dd></div>
          <div><dt class="text-xs text-muted-foreground">空闲超时</dt><dd class="font-mono">{{ snapshot.stream_idle_s }} 秒</dd></div>
          <div><dt class="text-xs text-muted-foreground">连续失败上限</dt><dd class="font-mono">{{ snapshot.max_consecutive_failures }}</dd></div>
          <div class="col-span-2 sm:col-span-3">
            <dt class="text-xs text-muted-foreground">启用的工具</dt>
            <dd class="mt-1 flex flex-wrap gap-1.5">
              <span v-for="t in snapshot.enabled_tools" :key="t" class="rounded-md bg-muted px-1.5 py-0.5 font-mono text-xs">{{ t }}</span>
            </dd>
          </div>
        </dl>
        <Collapsible class="mt-4">
          <CollapsibleTrigger class="text-xs font-medium text-foreground/80 hover:text-foreground">
            展开系统提示词
          </CollapsibleTrigger>
          <CollapsibleContent>
            <pre class="mt-2 rounded-lg bg-muted/60 p-3 font-mono text-xs leading-relaxed whitespace-pre-wrap">{{ snapshot.system_prompt }}</pre>
          </CollapsibleContent>
        </Collapsible>
      </section>
    </template>
  </ManagementPage>
</template>
