<script setup lang="ts">
import { RefreshCwIcon } from '@lucide/vue'
import { onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import ManagementPage from '@/components/ManagementPage.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { Button } from '@/components/ui/button'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { api } from '@/lib/api'
import { formatCost, formatDuration, formatTime, formatTokens, STOP_REASON_LABELS } from '@/lib/format'
import type { Run } from '@/lib/types'

const PAGE = 50
const router = useRouter()
const status = ref('all')
const runs = ref<Run[]>([])
const total = ref(0)
const loading = ref(false)
const loadFailed = ref(false)
let latestRequest = 0
const selectedIds = ref<string[]>([])

async function load(reset = true) {
  const request = ++latestRequest
  loadFailed.value = false
  loading.value = true
  if (reset) {
    runs.value = []
    total.value = 0
  }
  try {
    const res = await api.listRuns({
      status: status.value === 'all' ? undefined : status.value,
      limit: PAGE,
      offset: reset ? 0 : runs.value.length,
    })
    if (request !== latestRequest) return
    runs.value = reset ? res.items : [...runs.value, ...res.items]
    total.value = res.total
  } catch {
    if (request === latestRequest) loadFailed.value = true
  } finally {
    if (request === latestRequest) loading.value = false
  }
}

onMounted(load)
watch(status, () => load())
</script>

<template>
  <ManagementPage title="运行记录" wide>
    <template #actions>
      <Button v-if="selectedIds.length" variant="ghost" @click="selectedIds = []">清除选择</Button>
      <Button
        variant="outline"
        :disabled="selectedIds.length !== 2"
        @click="router.push({ name: 'run-compare', params: { first: selectedIds[0], second: selectedIds[1] } })"
      >
        对照运行（{{ selectedIds.length }}/2）
      </Button>
      <Button variant="outline" size="icon" title="刷新" aria-label="刷新" :disabled="loading" @click="load()">
        <RefreshCwIcon :class="loading && 'animate-spin'" />
      </Button>
    </template>

    <div class="flex min-w-0 flex-wrap items-center justify-between gap-3">
      <Tabs v-model="status" class="max-w-full">
        <TabsList class="max-w-full" aria-label="运行状态">
          <TabsTrigger value="all">全部</TabsTrigger>
          <TabsTrigger value="completed">完成</TabsTrigger>
          <TabsTrigger value="failed">失败</TabsTrigger>
          <TabsTrigger value="cancelled">已取消</TabsTrigger>
          <TabsTrigger value="awaiting_confirmation">待确认</TabsTrigger>
        </TabsList>
      </Tabs>
      <span v-if="!loading && !loadFailed" class="text-sm text-muted-foreground">共 {{ total }} 次</span>
    </div>

    <div v-if="runs.length" class="min-w-0 overflow-x-auto rounded-xl border">
      <table class="block w-full text-left text-sm xl:table">
        <thead class="hidden bg-muted/40 text-xs whitespace-nowrap text-muted-foreground xl:table-header-group">
          <tr class="border-b">
            <th scope="col" class="w-12 p-3 text-center font-medium">选择</th>
            <th class="p-3 font-medium">时间</th>
            <th class="p-3 font-medium">输入</th>
            <th class="p-3 font-medium">状态</th>
            <th class="p-3 font-medium">模型</th>
            <th class="p-3 text-right font-medium">模型 / 工具</th>
            <th class="p-3 text-right font-medium">Tokens</th>
            <th class="p-3 text-right font-medium">费用</th>
            <th class="p-3 text-right font-medium">耗时</th>
          </tr>
        </thead>
        <tbody class="block divide-y xl:table-row-group">
          <tr
            v-for="r in runs"
            :key="r.id"
            class="grid cursor-pointer grid-cols-2 items-center gap-2 p-4 transition-colors hover:bg-muted/40 sm:grid-cols-4 xl:table-row xl:[&>td]:p-3"
            :class="selectedIds.includes(r.id) && 'bg-muted/50'"
            @click="router.push(`/settings/runs/${r.id}`)"
          >
            <td class="col-start-2 row-start-1 text-right sm:col-start-4 xl:text-center" @click.stop>
              <input
                v-model="selectedIds"
                type="checkbox"
                :value="r.id"
                :disabled="selectedIds.length >= 2 && !selectedIds.includes(r.id)"
                :aria-label="`选择运行 ${r.id} 进行对照`"
                class="size-4 align-middle accent-primary"
              />
            </td>
            <td class="col-start-1 row-start-1 text-xs tabular-nums text-muted-foreground sm:col-span-3 xl:whitespace-nowrap">
              {{ formatTime(r.started_at) }}
            </td>
            <td class="col-span-full min-w-0 xl:max-w-64 2xl:max-w-xs">
              <RouterLink :to="`/settings/runs/${r.id}`" class="block truncate hover:underline" @click.stop>
                {{ r.input_text || '查看运行详情' }}
              </RouterLink>
              <div class="truncate text-xs text-muted-foreground">{{ r.session_title }}</div>
            </td>
            <td class="col-span-full sm:col-span-2">
              <div class="flex flex-wrap items-center gap-1.5">
                <StatusBadge :status="r.status" />
                <span v-if="r.stop_reason && r.stop_reason !== 'final_answer'" class="text-xs text-muted-foreground">
                  {{ STOP_REASON_LABELS[r.stop_reason] ?? r.stop_reason }}
                </span>
              </div>
            </td>
            <td class="col-span-full truncate font-mono text-xs text-muted-foreground sm:col-span-2 xl:max-w-40" :title="r.config_snapshot?.model">
              {{ r.config_snapshot?.model ?? '—' }}
            </td>
            <td class="tabular-nums xl:text-right">
              <span class="text-xs text-muted-foreground xl:hidden">模型 / 工具 </span>{{ r.llm_calls }} / {{ r.tool_calls }}
            </td>
            <td class="tabular-nums xl:text-right">
              <span class="text-xs text-muted-foreground xl:hidden">Tokens </span>{{ formatTokens(r.input_tokens + r.output_tokens) }}
            </td>
            <td class="tabular-nums xl:text-right">
              <span class="text-xs text-muted-foreground xl:hidden">费用 </span>{{ formatCost(r.cost_cny) }}
            </td>
            <td class="tabular-nums xl:text-right">
              <span class="text-xs text-muted-foreground xl:hidden">耗时 </span>{{ formatDuration(r.duration_ms) }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-else-if="!loadFailed" role="status" class="rounded-xl border py-16 text-center text-sm text-muted-foreground">
      {{ loading ? '加载中…' : '还没有运行记录' }}
    </div>
    <div v-if="loadFailed" role="alert" class="flex items-center justify-center gap-3">
      <p class="text-sm text-destructive">运行记录加载失败</p>
      <Button variant="outline" @click="load(!runs.length)">重试</Button>
    </div>
    <div v-else-if="runs.length < total" class="flex justify-center">
      <Button variant="outline" :disabled="loading" @click="load(false)">加载更多</Button>
    </div>
  </ManagementPage>
</template>
