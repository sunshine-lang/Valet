<script setup lang="ts">
import {
  ActivityIcon,
  ChevronDownIcon,
  ChevronRightIcon,
  ClapperboardIcon,
  CloudSunIcon,
  GitCompareIcon,
  NewspaperIcon,
} from '@lucide/vue'
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AgentOrb from '@/components/AgentOrb.vue'
import Composer from '@/components/Composer.vue'
import FileName from '@/components/FileName.vue'
import ConfirmationCard from '@/components/ConfirmationCard.vue'
import MarkdownText from '@/components/MarkdownText.vue'
import MessageActions from '@/components/MessageActions.vue'
import ModelSetupNotice from '@/components/ModelSetupNotice.vue'
import PageHeader from '@/components/PageHeader.vue'
import RunActivity from '@/components/RunActivity.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import ToolCallCard from '@/components/ToolCallCard.vue'
import TraceDrawer from '@/components/TraceDrawer.vue'
import { Button } from '@/components/ui/button'
import { api } from '@/lib/api'
import { formatCost, formatTokens, STOP_REASON_LABELS } from '@/lib/format'
import type { AgentConfig, Attachment, Message, ProviderInfo, Run, ToolInfo, WriteReceipt } from '@/lib/types'
import { useChatStore } from '@/stores/chat'
import { useSessionsStore } from '@/stores/sessions'

const route = useRoute()
const router = useRouter()
const chat = useChatStore()
const sessions = useSessionsStore()

const agentConfig = ref<AgentConfig | null>(null)
const tools = ref<ToolInfo[]>([])
const catalogSkills = ref<{ name: string; title: string; description: string; source?: string; installed?: boolean }[]>([])
const providers = ref<ProviderInfo[]>([])
const models = computed(() => {
  const config = agentConfig.value
  const unset = !config?.provider || (config.provider === 'custom' && !config.api_base)
  const id = unset ? 'dashscope' : config?.provider
  return providers.value.find((item) => item.id === id)?.models ?? []
})
const input = ref('')
const previewPrompt = ref('')
const composer = ref<{ focus: () => void }>()
const traceOpen = ref(false)
const traceRunId = ref<string | null>(null)
const scroller = ref<HTMLElement>()
const stickToBottom = ref(true)
let lastScrollTop = 0
const thinkingPref = ref<Record<string, boolean>>({})

function thinkingOpen(key: string, live: boolean) {
  if (key in thinkingPref.value) return thinkingPref.value[key]
  return live
}

function toggleThinking(key: string, live: boolean) {
  thinkingPref.value = { ...thinkingPref.value, [key]: !thinkingOpen(key, live) }
}

function onScroll() {
  const el = scroller.value
  if (!el) return
  const distance = el.scrollHeight - el.scrollTop - el.clientHeight
  const movedUp = el.scrollTop < lastScrollTop - 2
  lastScrollTop = el.scrollTop
  if (movedUp && distance > 80) stickToBottom.value = false
  else if (distance <= 80) stickToBottom.value = true
}

function scrollToBottom() {
  const el = scroller.value
  if (!el) return
  el.scrollTo({ top: el.scrollHeight })
  lastScrollTop = el.scrollTop
}

const agentName = computed(() => sessions.agentName)
const modelReady = computed(() => sessions.llmConfigured === true && sessions.backendOnline === true)

const PROBES = [
  { icon: CloudSunIcon, label: '杭州天气预报', prompt: '帮我查一下杭州今天的天气' },
  { icon: GitCompareIcon, label: '查找最近代码修改', prompt: '帮我看一下最近两次改动，好像给我项目改坏了' },
  { icon: ClapperboardIcon, label: '推荐几部经典电影', prompt: '推荐几部评分比较高的高分经典电影，并说明亮点' },
  { icon: NewspaperIcon, label: '每日 AI 新闻推送', prompt: '关注当天 AI 领域的重要动态，用简体中文整理 5 条，每条写清发生了什么、为什么值得看' },
]

const emptyPlaceholder = computed(() =>
  previewPrompt.value ? '' : '问点什么，或者指向下面的推荐任务看看提示…',
)

const composerPlaceholder = computed(() => {
  if (chat.pending) return '有待确认的操作；直接发新消息会作废它'
  if (chat.busy) return '插一句，消息会先保存'
  return `给 ${agentName.value} 发消息…`
})

const sessionId = computed(() => (route.params.id as string | undefined) ?? null)
const title = computed(() => sessions.sessions.find((s) => s.id === sessionId.value)?.title ?? '新对话')
const isEmpty = computed(() => !sessionId.value && chat.messages.length === 0)

watch(
  sessionId,
  (id) => {
    input.value = ''
    previewPrompt.value = ''
    traceRunId.value = null
    if (id) chat.open(id)
    else chat.reset()
  },
  { immediate: true },
)

function charsToTokens(text: string) {
  if (!text) return 0
  return Math.ceil(text.length / 2)
}

const contextEstimate = computed(() => {
  const config = agentConfig.value
  const limit = config?.max_input_tokens && config.max_input_tokens > 0 ? config.max_input_tokens : 131_072
  const system = charsToTokens(
    [config?.system_prompt ?? '', config?.thinking_effort && config.thinking_effort !== 'off' ? '思考过程必须使用简体中文，不要用英文展开推理。' : ''].join('\n'),
  )
  const enabled = new Set(config?.enabled_tools ?? [])
  const toolTokens = tools.value
    .filter((tool) => enabled.has(tool.name))
    .reduce((sum, tool) => sum + charsToTokens(`${tool.name}\n${tool.description}\n${JSON.stringify(tool.parameters)}`), 0)
  let messages = charsToTokens(input.value) + charsToTokens(chat.draft?.text ?? '') + charsToTokens(chat.thinking?.text ?? '')
  for (const message of chat.messages) {
    messages += charsToTokens(message.content || '')
    messages += charsToTokens(message.reasoning || '')
    if (message.tool_calls) messages += charsToTokens(JSON.stringify(message.tool_calls))
  }
  const skills = catalogSkills.value.reduce(
    (sum, skill) => sum + charsToTokens(`${skill.name}：${skill.description}`),
    0,
  )
  return { limit, system, tools: toolTokens, messages, skills }
})

onMounted(async () => {
  await sessions.checkHealth()
  try {
    const [cfg, list, installed] = await Promise.all([
      api.getAgentConfig(),
      api.listProviders(),
      api.listSkills(),
    ])
    agentConfig.value = cfg.config
    providers.value = list
    catalogSkills.value = installed.skills.filter(
      (skill) => skill.source === 'builtin' || skill.source === 'user' || skill.installed,
    )
  } catch {
    agentConfig.value = null
  }
  try {
    tools.value = await api.listTools()
  } catch {
    tools.value = []
  }
})

async function patchConfig(partial: Partial<AgentConfig>) {
  if (!agentConfig.value) return
  const previous = agentConfig.value
  agentConfig.value = { ...previous, ...partial }
  try {
    const res = await api.updateAgentConfig(agentConfig.value)
    agentConfig.value = res.config
  } catch {
    agentConfig.value = previous
  }
}

interface RunGroup {
  key: string
  run: Run | undefined
  users: Message[]
  assistant: Message[]
}

const toolResults = computed(() => {
  const map: Record<string, Message> = {}
  const owners: Record<string, string> = {}
  for (const m of chat.messages) {
    if (m.role === 'assistant') {
      for (const call of m.tool_calls ?? []) owners[call.id] = m.id
    } else if (m.role === 'tool' && m.tool_call_id && owners[m.tool_call_id]) {
      map[`${owners[m.tool_call_id]}:${m.tool_call_id}`] = m
    }
  }
  return map
})

const groups = computed<RunGroup[]>(() => {
  const out: RunGroup[] = []
  for (const m of chat.messages) {
    if (m.role === 'user') {
      const last = out.at(-1)
      if (last && m.run_id && last.users[0]?.run_id === m.run_id) last.users.push(m)
      else out.push({ key: m.id, run: m.run_id ? chat.runsById[m.run_id] : undefined, users: [m], assistant: [] })
    } else if (m.role === 'assistant') {
      out.at(-1)?.assistant.push(m)
    }
  }
  return out
})

const latestRunId = computed(() => chat.runs.at(-1)?.id ?? null)
const writeLabels: Record<WriteReceipt['state'], string> = {
  written: '已写入',
  reused: '已复用上次写入',
  uncertain: '写入待核对',
  changed: '写入后文件已改变',
  not_written: '未写入',
}

function visibleAnswers(g: RunGroup) {
  const error = g.run?.status === 'failed' ? g.run.error?.trim() : null
  return g.assistant.filter(m => m.content?.trim() && m.content.trim() !== error)
}

const confirmingRun = ref<string | null>(null)
watch(() => chat.recovery?.runId, () => { confirmingRun.value = null })

function rerun(id: string) {
  const action = chat.recovery
  if (action?.action !== 'rerun' || action.runId !== id || confirmingRun.value !== id) return
  confirmingRun.value = null
  const m = action.message
  void submit(m.content, m.attachments ?? [], m.skill_names ?? [])
}

function isLive(g: RunGroup) {
  return !!g.run && g.run.id === chat.activeRunId
}

function isWorking(g: RunGroup) {
  if (isLive(g)) return true
  const status = g.run?.status
  return status === 'running' || status === 'awaiting_confirmation'
}

function hasActivityBody(g: RunGroup) {
  if (g.assistant.some((m) => m.reasoning || (m.tool_calls?.length ?? 0) > 0)) return true
  return chat.thinking?.runId === g.run?.id
}

function openTrace(runId: string | null) {
  traceRunId.value = runId
  traceOpen.value = true
}

function skillTitle(name: string) {
  return catalogSkills.value.find((skill) => skill.name === name)?.title ?? name
}

async function submit(text: string, files: (File | Attachment)[] = [], skills: string[] = []) {
  if (!modelReady.value) {
    router.push('/settings/model')
    return
  }
  stickToBottom.value = true
  const sending = chat.send(text, files, skills)
  if (!sessionId.value && chat.sessionId) router.replace(`/c/${chat.sessionId}`)
  await sending
}

function previewProbe(prompt: string) {
  if (input.value.trim()) return
  previewPrompt.value = prompt
}

function clearProbePreview() {
  previewPrompt.value = ''
}

function useProbe(prompt: string) {
  input.value = prompt
  previewPrompt.value = ''
  nextTick(() => composer.value?.focus())
}

watch(
  () => [chat.messages.length, chat.pendingInputs.length, chat.outgoing.length,
    chat.draft?.text.length, chat.thinking?.text.length, chat.pending?.step_id, chat.writeReceipts.length, chat.activeRunId],
  async () => {
    if (!stickToBottom.value) return
    await nextTick()
    scrollToBottom()
  },
)
</script>

<template>
  <PageHeader :title="isEmpty ? '新对话' : title">
    <template #actions>
      <Button
        v-if="!isEmpty"
        variant="outline"
        size="sm"
        class="rounded-lg"
        @click="openTrace(traceRunId ?? chat.activeRunId ?? latestRunId)"
      >
        <span v-if="chat.busy" class="size-1.5 animate-pulse rounded-full bg-foreground" />
        <ActivityIcon v-else />
        追踪
      </Button>
    </template>
  </PageHeader>

  <!-- 空状态 -->
  <div v-if="isEmpty" class="flex min-h-0 flex-1 flex-col items-center overflow-y-auto px-6">
    <div class="flex w-full max-w-[40em] flex-1 flex-col items-center justify-center py-12">
      <h2 class="text-balance text-center text-2xl font-semibold tracking-tight">想让 {{ agentName }} 做什么？</h2>
      <Button v-if="sessions.llmConfigured === false" class="mt-6 rounded-lg" as-child>
        <RouterLink to="/settings/model">去配置模型</RouterLink>
      </Button>
      <div v-else-if="modelReady" class="mt-8 w-full">
        <Composer
          ref="composer"
          v-model="input"
          hero
          :model="agentConfig?.model"
          :models="models"
          :effort="agentConfig?.thinking_effort"
          :allow-images="agentConfig?.image_input === true"
          :skills="catalogSkills"
          :context="contextEstimate"
          :permission="chat.permissionMode"
          :preview-text="previewPrompt"
          @update:permission="chat.permissionMode = $event"
          @update:model="patchConfig({ model: $event })"
          @update:effort="patchConfig({ thinking_effort: $event as AgentConfig['thinking_effort'] })"
          :placeholder="emptyPlaceholder"
          @submit="submit"
        />
      </div>
      <div v-if="modelReady" class="mt-4 flex flex-wrap justify-center gap-2">
        <button
          v-for="p in PROBES"
          :key="p.label"
          class="inline-flex h-8 items-center gap-1.5 rounded-lg bg-muted px-3 text-[13px] text-foreground/80 ring-1 ring-transparent transition hover:bg-background hover:text-foreground hover:ring-border"
          @mouseenter="previewProbe(p.prompt)"
          @mouseleave="clearProbePreview"
          @click="useProbe(p.prompt)"
        >
          <component :is="p.icon" class="size-3.5 opacity-70" />
          {{ p.label }}
        </button>
      </div>
    </div>
  </div>

  <!-- 对话 -->
  <template v-else>
    <div ref="scroller" class="min-h-0 flex-1 overflow-y-auto" @scroll="onScroll">
      <div class="mx-auto max-w-[40em] space-y-8 px-6 py-8">
        <p v-if="chat.loading" class="text-center text-sm text-muted-foreground">加载中…</p>

        <section v-for="g in groups" :key="g.key" class="space-y-4">
          <div v-for="(user, index) in g.users" :key="user.id" class="flex flex-col items-end gap-1">
            <span v-if="index" class="text-xs text-muted-foreground">已加入本轮的补充要求</span>
            <div class="max-w-[80%] rounded-2xl bg-muted px-4 py-2.5 text-[14px] leading-6">
              <div v-if="user.attachments?.length" class="mb-2 flex flex-wrap gap-2">
                <template v-for="file in user.attachments" :key="file.path">
                  <a v-if="file.kind === 'image'" :href="file.url" target="_blank" class="block">
                    <img :src="file.url" :alt="file.name" class="max-h-40 max-w-full rounded-lg" />
                  </a>
                  <a
                    v-else
                    :href="file.url"
                    class="inline-flex max-w-full items-center rounded-lg bg-background px-2 py-1 text-xs"
                  >
                    <FileName :name="file.name" />
                  </a>
                </template>
              </div>
              <div v-if="user.skill_names?.length" class="mb-1.5 flex flex-wrap gap-1">
                <span
                  v-for="name in user.skill_names"
                  :key="name"
                  class="rounded-md bg-background px-1.5 py-0.5 text-[11px] text-muted-foreground"
                >
                  {{ skillTitle(name) }}
                </span>
              </div>
              <p v-if="user.content" class="whitespace-pre-wrap">{{ user.content }}</p>
            </div>
            <MessageActions v-if="user.content" :message="user" />
          </div>

          <div class="space-y-4">
            <div class="flex items-center gap-2.5">
              <AgentOrb :active="isLive(g)" :letter="agentName.slice(0, 1)" />
              <span class="text-[15px] font-semibold tracking-tight">{{ agentName }}</span>
            </div>
            <div class="min-w-0 space-y-2.5">
              <RunActivity
                v-if="g.run"
                :working="isWorking(g)"
                :has-body="hasActivityBody(g)"
                :status="g.run.status"
                :started-at="g.run.started_at"
                :ended-at="g.run.ended_at"
                :duration-ms="g.run.duration_ms"
              >
                <template v-for="m in g.assistant" :key="m.id">
                  <div v-if="m.reasoning && g.run" class="text-[13px] text-muted-foreground">
                    <button type="button" class="inline-flex items-center gap-1 py-0.5 hover:text-foreground/70" @click="toggleThinking(m.id, false)">
                      <ChevronDownIcon v-if="thinkingOpen(m.id, false)" class="size-3.5" />
                      <ChevronRightIcon v-else class="size-3.5" />
                      深度思考
                    </button>
                    <MarkdownText v-show="thinkingOpen(m.id, false)" :source="m.reasoning" class="mt-1 text-[12px] leading-6 text-muted-foreground/80" />
                  </div>
                  <ToolCallCard
                    v-for="tc in m.tool_calls ?? []"
                    :key="tc.id"
                    :call="tc"
                    :result="toolResults[`${m.id}:${tc.id}`]"
                    :awaiting="chat.pending?.tool_call_id === tc.id && g.run?.id === latestRunId && g.assistant.at(-1)?.id === m.id"
                    :live="isLive(g)"
                  />
                </template>
                <div v-if="chat.thinking && g.run && chat.thinking.runId === g.run.id" class="text-[13px] text-muted-foreground">
                  <button type="button" class="inline-flex items-center gap-1 py-0.5 hover:text-foreground/70" @click="toggleThinking(`live:${g.run.id}`, true)">
                    <ChevronDownIcon v-if="thinkingOpen(`live:${g.run.id}`, true)" class="size-3.5" />
                    <ChevronRightIcon v-else class="size-3.5" />
                    深度思考
                  </button>
                  <MarkdownText v-show="thinkingOpen(`live:${g.run.id}`, true)" :source="chat.thinking.text" class="mt-1 text-[12px] leading-6 text-muted-foreground/80" />
                </div>
              </RunActivity>

              <div
                v-for="item in chat.writeReceipts.filter(r => r.run_id === g.run?.id)"
                :key="item.step_id"
                class="flex flex-wrap items-baseline gap-x-2 text-xs text-muted-foreground"
                :class="{ 'text-amber-700 dark:text-amber-400': item.state === 'uncertain' }"
              >
                <span class="font-medium">{{ writeLabels[item.state] }}</span>
                <span class="wrap-anywhere font-mono">{{ item.path }}</span>
                <span v-if="item.state === 'uncertain'">请先核对文件，避免重复写入。</span>
              </div>

              <div
                v-for="m in visibleAnswers(g)"
                :key="m.id"
                class="space-y-1"
              >
                <MarkdownText :source="m.content" class="text-[14px] leading-7" />
                <MessageActions :message="m" />
              </div>

              <MarkdownText
                v-if="chat.draft?.text.trim() && chat.draft.runId === g.run?.id"
                :source="chat.draft.text"
                streaming
                class="text-[14px] leading-7"
              />

              <ConfirmationCard
                v-if="chat.pending && chat.pending.run_id === g.run?.id"
                :key="chat.pending.step_id"
                :pending="chat.pending"
                :disabled="chat.busy || !!chat.outgoing.length || chat.syncFailed"
                @decide="chat.confirm"
              />

              <div
                v-if="g.run?.status === 'failed' && !isLive(g)"
                class="space-y-2 rounded-lg bg-destructive/10 px-3 py-2 text-xs leading-5"
              >
                <p class="wrap-anywhere text-destructive">{{ g.run.error?.trim() || STOP_REASON_LABELS[g.run.stop_reason ?? ''] || '任务未完成' }}</p>
                <template v-if="chat.recovery?.runId === g.run.id">
                  <div v-if="chat.recovery.action === 'answer'" class="flex flex-wrap items-center gap-2">
                    <span>只根据已有结果补一次回答，不会重新执行操作。</span>
                    <Button size="sm" variant="outline" @click="chat.answerOnly(g.run.id)">仅补答</Button>
                  </div>
                  <div v-else-if="confirmingRun === g.run.id" class="flex flex-wrap items-center gap-2">
                    <span>{{ chat.recovery.usedTools ? '重新执行可能再次写入文件或运行命令，请先核对已有结果。' : '将重新发送原消息，开始一次新任务。' }}</span>
                    <Button size="sm" variant="outline" @click="rerun(g.run.id)">确认重新执行</Button>
                    <Button size="sm" variant="ghost" @click="confirmingRun = null">取消</Button>
                  </div>
                  <Button v-else size="sm" variant="outline" @click="confirmingRun = g.run.id">重新执行</Button>
                </template>
              </div>

              <p v-if="g.run?.status === 'completed' && g.run.stop_reason === 'stream_idle'" class="text-xs text-amber-700 dark:text-amber-400">
                模型停止输出，回答可能不完整。
              </p>
              <div v-if="g.run && !isLive(g)" class="flex flex-wrap items-center gap-2 pt-1 text-[11.5px] text-muted-foreground">
                <StatusBadge v-if="g.run.status !== 'failed' && (g.run.status !== 'completed' || g.run.stop_reason !== 'final_answer')" :status="g.run.status" />
                <span v-if="g.run.status !== 'failed' && g.run.stop_reason && !['final_answer', 'stream_idle'].includes(g.run.stop_reason)">
                  {{ STOP_REASON_LABELS[g.run.stop_reason] ?? g.run.stop_reason }}
                </span>
                <span class="tabular-nums">{{ formatTokens(g.run.input_tokens + g.run.output_tokens) }} tokens</span>
                <span>·</span>
                <span class="tabular-nums">{{ formatCost(g.run.cost_cny) }}</span>
                <button class="ml-1 font-medium text-foreground/80 underline-offset-4 hover:underline" @click="openTrace(g.run.id)">
                  查看追踪
                </button>
              </div>
            </div>
          </div>
        </section>
        <section v-if="chat.pendingInputs.length || chat.outgoing.length" aria-label="消息发送状态" aria-live="polite" class="space-y-3">
          <div v-for="item in chat.pendingInputs" :key="item.client_message_id" class="ml-auto max-w-[85%] rounded-xl border px-4 py-3 text-sm">
            <p v-if="item.content" class="whitespace-pre-wrap wrap-anywhere">{{ item.content }}</p>
            <div class="flex flex-wrap gap-2 text-xs text-muted-foreground">
              <a v-for="file in item.attachments" :key="file.path" :href="file.url" class="max-w-full underline"><FileName :name="file.name" /></a>
              <span v-for="skill in item.skill_names" :key="skill">{{ skillTitle(skill) }}</span>
            </div>
            <div class="mt-2 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
              <span>{{ item.awaiting_response ? '已保存，尚未收到模型回应' : '已保存，待处理' }}</span>
              <template v-if="!chat.busy && !chat.pending">
                <Button size="sm" variant="outline" :disabled="!!chat.inputAction || !!chat.outgoing.length || chat.syncFailed" @click="chat.resolveInput(item, 'continue')">继续处理</Button>
                <Button size="sm" variant="ghost" :disabled="!!chat.inputAction || !!chat.outgoing.length || chat.syncFailed" @click="chat.resolveInput(item, 'discard')">放弃</Button>
              </template>
            </div>
          </div>
          <div v-for="item in chat.outgoing" :key="item.id" class="ml-auto max-w-[85%] rounded-xl bg-muted px-4 py-3 text-sm">
            <p v-if="item.text" class="whitespace-pre-wrap wrap-anywhere">{{ item.text }}</p>
            <div class="flex flex-wrap gap-2 text-xs text-muted-foreground">
              <span v-for="(file, index) in item.files" :key="index" class="max-w-full"><FileName :name="file.name" /></span>
              <span v-for="skill in item.skills" :key="skill">{{ skillTitle(skill) }}</span>
            </div>
            <div class="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
              <span v-if="item.state === 'waiting'">等上一条确认后发送</span>
              <span v-else-if="item.state === 'sending'">发送中…</span>
              <span v-else-if="item.state === 'checking'">正在核对收件状态…</span>
              <template v-else>
                <span class="text-destructive">{{ item.error }}</span>
                <Button size="sm" variant="outline" @click="chat.retry(item)">{{ item.state === 'unknown' ? '核对状态' : '重试发送' }}</Button>
                <Button size="sm" variant="ghost" @click="chat.dismiss(item)">移除本地副本</Button>
              </template>
            </div>
          </div>
          <p v-if="chat.outgoing.length" class="text-right text-xs text-muted-foreground">未确认的内容仅在本页保留，请勿刷新或关闭。</p>
        </section>
      </div>
    </div>

    <div class="mx-auto w-full max-w-[40em] px-6 pb-5">
      <ModelSetupNotice v-if="sessions.llmConfigured === false" class="mb-4" />
      <div v-if="sessionId && chat.syncFailed" role="status" class="mb-2 flex items-center gap-2 text-sm text-muted-foreground">
        暂时无法核对会话状态
        <Button size="sm" variant="outline" :disabled="chat.loading" @click="chat.open(sessionId)">重新加载</Button>
      </div>
      <div v-if="chat.sessionId === sessionId && chat.outputs.length" class="mb-2 flex flex-wrap gap-2">
        <a
          v-for="file in chat.outputs"
          :key="file.path"
          :href="`/api/sessions/${sessionId}/files/content?path=${encodeURIComponent(file.path)}`"
          class="inline-flex max-w-full items-center rounded-lg bg-muted px-2.5 py-1 text-xs"
        >
          <FileName :name="file.name" />
        </a>
      </div>
      <Composer
        :key="sessionId ?? 'new'"
        v-model="input"
        :busy="chat.busy"
        :disabled="!modelReady || chat.loading || !!chat.inputAction || chat.syncFailed"
        :model="agentConfig?.model"
        :models="models"
        :effort="agentConfig?.thinking_effort"
        :allow-images="agentConfig?.image_input === true"
        :skills="catalogSkills"
        :context="contextEstimate"
        :permission="chat.permissionMode"
        @update:permission="chat.permissionMode = $event"
        @update:model="patchConfig({ model: $event })"
        @update:effort="patchConfig({ thinking_effort: $event as AgentConfig['thinking_effort'] })"
        :placeholder="composerPlaceholder"
        @submit="submit"
        @stop="chat.cancel"
      />
    </div>
  </template>

  <TraceDrawer v-model:open="traceOpen" :run-id="traceRunId ?? chat.activeRunId ?? latestRunId" :live-run-id="chat.activeRunId" />
</template>
