<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import TraceTimeline from '@/components/TraceTimeline.vue'
import { Button } from '@/components/ui/button'
import { ApiError } from '@/lib/api'
import { formatTime } from '@/lib/format'
import { useTraceStore } from '@/stores/traces'

const props = defineProps<{ runId: string }>()
const traces = useTraceStore()
const trace = computed(() => traces.traces[props.runId])
const loading = ref(true)
const error = ref('')

async function load() {
  loading.value = true
  error.value = ''
  try {
    await traces.load(props.runId)
  } catch (reason) {
    error.value = reason instanceof ApiError && reason.status === 404 ? '这条运行记录不存在' : '加载运行记录失败'
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <section :aria-label="`运行 ${runId}`" class="min-w-0 space-y-4 rounded-xl border p-4 wrap-anywhere sm:p-6">
    <header class="space-y-2 border-b pb-4">
      <div class="flex items-baseline justify-between gap-2">
        <h2 class="font-mono text-sm font-semibold">{{ runId.slice(0, 8) }}</h2>
        <RouterLink :to="`/settings/runs/${runId}`" class="text-xs text-muted-foreground underline">运行详情</RouterLink>
      </div>
      <template v-if="!loading && !error && trace">
        <p class="text-xs text-muted-foreground">
          {{ formatTime(trace.run.started_at) }} · {{ trace.run.config_snapshot?.model ?? '模型未知' }}
        </p>
        <p class="text-sm leading-6 whitespace-pre-wrap">{{ trace.run.input_text }}</p>
      </template>
    </header>
    <p v-if="loading" role="status" class="text-sm text-muted-foreground">加载中…</p>
    <div v-else-if="error" class="flex items-center gap-3">
      <p role="alert" class="text-sm text-destructive">{{ error }}</p>
      <Button variant="outline" size="sm" @click="load">重试</Button>
    </div>
    <TraceTimeline v-else-if="trace" :trace="trace" class="max-sm:[&>.grid]:grid-cols-2" />
  </section>
</template>
