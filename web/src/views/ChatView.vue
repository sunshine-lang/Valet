<script setup lang="ts">
import {
  ActivityIcon,
  CircleAlertIcon,
  ClapperboardIcon,
  CloudSunIcon,
  GitCompareIcon,
  MessageCircleDashedIcon,
  NewspaperIcon,
} from '@lucide/vue'
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { toast } from 'vue-sonner'
import ChatAttachment from '@/components/ChatAttachment.vue'
import Composer from '@/components/Composer.vue'
import ConfirmationCard from '@/components/ConfirmationCard.vue'
import MarkdownText from '@/components/MarkdownText.vue'
import MessageActions from '@/components/MessageActions.vue'
import ModelSetupNotice from '@/components/ModelSetupNotice.vue'
import PageHeader from '@/components/PageHeader.vue'
import ReasoningStep from '@/components/ReasoningStep.vue'
import RunActivity from '@/components/RunActivity.vue'
import ToolCallCard from '@/components/ToolCallCard.vue'
import TraceDrawer from '@/components/TraceDrawer.vue'
import { Button } from '@/components/ui/button'
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty'
import { Marker, MarkerContent, MarkerIcon } from '@/components/ui/marker'
import { Message, MessageContent, MessageFooter } from '@/components/ui/message'
import {
  MessageScroller, MessageScrollerButton, MessageScrollerContent,
  MessageScrollerItem, MessageScrollerProvider, MessageScrollerViewport,
} from '@/components/ui/message-scroller'
import { Spinner } from '@/components/ui/spinner'
import UserMessage from '@/components/UserMessage.vue'
import { api, ApiError } from '@/lib/api'
import { formatCost, formatTokens, STOP_REASON_LABELS } from '@/lib/format'
import type { AgentConfig, Attachment, Message as ChatMessage, ProviderInfo, Run, ToolInfo, WriteReceipt } from '@/lib/types'
import { useChatStore } from '@/stores/chat'
import { useSessionsStore } from '@/stores/sessions'

const route = useRoute()
const router = useRouter()
const chat = useChatStore()
const sessions = useSessionsStore()

const agentConfig = ref<AgentConfig | null>(null)
const savingConfig = ref(false)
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
const agentName = computed(() => sessions.agentName)
const modelReady = computed(() => sessions.llmConfigured === true && sessions.backendOnline === true)

const PROBES = [
  { icon: CloudSunIcon, label: '杭州天气预报', prompt: '帮我查一下杭州今天的天气' },
  { icon: GitCompareIcon, label: '查找最近代码修改', prompt: '帮我看一下最近两次改动，好像给我项目改坏了' },
  { icon: ClapperboardIcon, label: '推荐几部经典电影', prompt: '推荐几部评分比较高的高分经典电影，并说明亮点' },
  { icon: NewspaperIcon, label: '每日 AI 新闻推送', prompt: '关注当天 AI 领域的重要动态，用简体中文整理 5 条，每条写清发生了什么、为什么值得看' },
]

const composerPlaceholder = computed(() => {
  if (chat.pending) return '发送新消息会取消当前待确认的操作…'
  if (chat.busy) return '补充要求，按 Enter 追加到本轮…'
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

async function loadChatOptions() {
  await sessions.checkHealth()
  if (!sessions.backendOnline) return
  const [cfg, list, installed, available] = await Promise.allSettled([
    api.getAgentConfig(), api.listProviders(), api.listSkills(), api.listTools(),
  ])
  if (cfg.status === 'fulfilled') agentConfig.value = cfg.value.config
  if (list.status === 'fulfilled') providers.value = list.value
  if (installed.status === 'fulfilled') {
    catalogSkills.value = installed.value.skills.filter(
      (skill) => skill.source === 'builtin' || skill.source === 'user' || skill.installed,
    )
  }
  if (available.status === 'fulfilled') tools.value = available.value
}

onMounted(loadChatOptions)

async function patchConfig(partial: Partial<AgentConfig>) {
  if (!agentConfig.value || savingConfig.value) return
  savingConfig.value = true
  try {
    const res = await api.updateAgentConfig({ ...agentConfig.value, ...partial })
    agentConfig.value = res.config
  } catch (error) {
    toast.error(error instanceof ApiError ? error.message : '设置保存失败，请重试')
  } finally {
    savingConfig.value = false
  }
}

interface RunGroup {
  key: string
  run: Run | undefined
  users: ChatMessage[]
  assistant: ChatMessage[]
  lastAssistant?: ChatMessage
}

const toolResults = computed(() => {
  const results = new Map<string, ChatMessage>()
  const owners = new Map<string, string>()
  for (const message of chat.messages) {
    // A provider may reuse the same tool call ID in another run or assistant turn.
    const scope = (message.run_id ?? '') + '/'
    for (const call of message.tool_calls ?? []) owners.set(scope + call.id, message.id)
    if (message.role !== 'tool' || !message.tool_call_id) continue
    const key = scope + message.tool_call_id
    const owner = owners.get(key)
    if (!owner) continue
    results.set(owner + ':' + message.tool_call_id, message)
    owners.delete(key)
  }
  return results
})

const groups = computed<RunGroup[]>(() => {
  const out: RunGroup[] = []
  for (const m of chat.messages) {
    if (m.role === 'user') {
      const last = out.at(-1)
      if (last && m.run_id && last.users[0]?.run_id === m.run_id) last.users.push(m)
      else out.push({ key: m.id, run: m.run_id ? chat.runsById[m.run_id] : undefined, users: [m], assistant: [] })
    } else if (m.role === 'assistant') {
      const group = out.at(-1)
      if (group) {
        group.assistant.push(m)
        group.lastAssistant = m
      }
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
  return g.assistant.some(message => message.reasoning || message.tool_calls?.length)
    || (!!chat.thinking && chat.thinking.runId === g.run?.id)
}

function openTrace(runId: string | null) {
  traceRunId.value = runId
  traceOpen.value = true
}

const skillTitles = computed(() => new Map(catalogSkills.value.map(skill => [skill.name, skill.title])))

async function submit(text: string, files: (File | Attachment)[] = [], skills: string[] = []) {
  if (!modelReady.value) {
    router.push('/settings/model')
    return
  }
  const sending = chat.send(text, files, skills)
  if (!sessionId.value && chat.sessionId) {
    const id = chat.sessionId
    await router.replace(`/c/${id}`)
    await nextTick()
    if (sessionId.value === id) composer.value?.focus()
  }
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
</script>

<template>
  <PageHeader :title="title">
    <template #actions>
      <Button v-if="latestRunId" variant="outline" size="sm" @click="openTrace(chat.activeRunId ?? latestRunId)">
        <ActivityIcon />运行追踪
      </Button>
    </template>
  </PageHeader>

  <div class="flex min-h-0 flex-1 flex-col" :class="isEmpty && 'overflow-y-auto'">
    <MessageScrollerProvider v-if="!isEmpty" :key="sessionId ?? 'new'" auto-scroll default-scroll-position="end">
      <MessageScroller class="flex-1">
        <MessageScrollerViewport>
          <MessageScrollerContent
            aria-label="聊天记录"
            :aria-busy="chat.busy || chat.loading"
            class="mx-auto w-full max-w-[52rem] gap-6 px-4 py-6 sm:px-8 sm:py-8"
          >
            <div v-if="chat.loading" class="flex items-center justify-center gap-2 py-6 text-sm text-muted-foreground">
              <Spinner />正在加载对话…
            </div>
            <template v-for="group in groups" :key="group.key">
              <MessageScrollerItem
                v-for="(user, index) in group.users"
                :key="user.id"
                :message-id="user.id"
                scroll-anchor
              >
                <UserMessage
                  :text="user.content"
                  :files="user.attachments"
                  :skills="user.skill_names"
                  :skill-titles="skillTitles"
                >
                  <span v-if="index">已加入本轮的补充要求</span>
                  <MessageActions v-if="user.content" :message="user" />
                </UserMessage>
              </MessageScrollerItem>

              <MessageScrollerItem :message-id="'reply-' + group.key">
                <Message :aria-label="agentName + ' 的回复'">
                  <MessageContent class="gap-3">
                    <RunActivity
                      v-if="group.run"
                      :working="isWorking(group)"
                      :has-body="hasActivityBody(group)"
                      :tool-calls="group.run.tool_calls"
                      :status="group.run.status"
                      :started-at="group.run.started_at"
                      :ended-at="group.run.ended_at"
                      :duration-ms="group.run.duration_ms"
                    >
                      <template v-for="message in group.assistant" :key="message.id">
                        <ReasoningStep v-if="message.reasoning" :text="message.reasoning" />
                        <ToolCallCard
                          v-for="call in message.tool_calls"
                          :key="call.id"
                          :call="call"
                          :result="toolResults.get(message.id + ':' + call.id)"
                          :awaiting="chat.pending?.run_id === group.run?.id && chat.pending?.tool_call_id === call.id && group.lastAssistant === message"
                          :live="isLive(group)"
                        />
                      </template>
                      <ReasoningStep
                        v-if="chat.thinking && chat.thinking.runId === group.run?.id"
                        :text="chat.thinking.text"
                        live
                      />
                    </RunActivity>

                    <div
                      v-for="item in chat.writeReceipts.filter(r => r.run_id === group.run?.id)"
                      :key="item.step_id"
                      class="flex flex-wrap items-baseline gap-x-2 text-xs text-muted-foreground"
                      :class="{ 'text-amber-700 dark:text-amber-400': item.state === 'uncertain' }"
                    >
                      <span class="font-medium">{{ writeLabels[item.state] }}</span>
                      <span class="wrap-anywhere font-mono">{{ item.path }}</span>
                      <span v-if="item.state === 'uncertain'">请先核对文件，避免重复写入。</span>
                    </div>

                    <template v-for="message in visibleAnswers(group)" :key="message.id">
                      <MarkdownText :source="message.content" />
                      <MessageActions
                        v-if="message !== group.lastAssistant || isLive(group) || !group.run"
                        :message="message"
                      />
                    </template>
                    <MarkdownText v-if="chat.draft?.text.trim() && chat.draft.runId === group.run?.id" :source="chat.draft.text" streaming />

                    <ConfirmationCard
                      v-if="chat.pending && chat.pending.run_id === group.run?.id"
                      :key="chat.pending.step_id"
                      :pending="chat.pending"
                      :disabled="chat.busy || !!chat.outgoing.length || chat.syncFailed"
                      @decide="chat.confirm"
                    />

                    <Marker v-if="group.run?.status === 'failed' && !isLive(group)" role="alert" class="flex-wrap">
                      <MarkerIcon class="text-destructive"><CircleAlertIcon /></MarkerIcon>
                      <MarkerContent class="flex-1 text-destructive wrap-anywhere">
                        {{ group.run.error?.trim() || STOP_REASON_LABELS[group.run.stop_reason ?? ''] || '任务未完成' }}
                      </MarkerContent>
                      <template v-if="chat.recovery?.runId === group.run.id">
                        <div v-if="chat.recovery.action === 'answer'" class="flex flex-wrap items-center gap-2">
                          <span>只根据已有结果补一次回答，不会重新执行操作。</span>
                          <Button size="sm" variant="outline" @click="chat.answerOnly(group.run.id)">仅补答</Button>
                        </div>
                        <div v-else-if="confirmingRun === group.run.id" class="flex flex-wrap items-center gap-2">
                          <span>{{ chat.recovery.usedTools ? '重新执行可能再次写入文件或运行命令，请先核对已有结果。' : '将重新发送原消息，开始一次新任务。' }}</span>
                          <Button size="sm" variant="outline" @click="rerun(group.run.id)">确认重新执行</Button>
                          <Button size="sm" variant="ghost" @click="confirmingRun = null">取消</Button>
                        </div>
                        <Button v-else size="sm" variant="outline" @click="confirmingRun = group.run.id">重新执行</Button>
                      </template>
                    </Marker>
                    <p v-if="group.run?.status === 'completed' && group.run.stop_reason === 'stream_idle'" class="text-xs text-amber-700 dark:text-amber-400">
                      模型停止输出，回答可能不完整。
                    </p>

                    <MessageFooter v-if="group.run && !isLive(group)" class="flex-wrap gap-x-2 gap-y-1 px-0 tabular-nums">
                      <MessageActions
                        v-if="group.lastAssistant && visibleAnswers(group).includes(group.lastAssistant)"
                        :message="group.lastAssistant"
                        class="-ml-2 mr-auto"
                      />
                      <span v-if="group.run.status !== 'failed' && group.run.stop_reason && !['final_answer', 'stream_idle', 'confirmation_required', 'user_cancelled', 'error'].includes(group.run.stop_reason)">
                        {{ STOP_REASON_LABELS[group.run.stop_reason] ?? group.run.stop_reason }}
                      </span>
                      <div class="flex items-center gap-2">
                        <span>{{ formatTokens(group.run.input_tokens + group.run.output_tokens) }} tokens</span>
                        <span aria-hidden="true">·</span>
                        <span>{{ formatCost(group.run.cost_cny) }}</span>
                        <Button variant="ghost" size="xs" @click="openTrace(group.run.id)">
                          <ActivityIcon />查看追踪
                        </Button>
                      </div>
                    </MessageFooter>
                  </MessageContent>
                </Message>
              </MessageScrollerItem>
            </template>

            <MessageScrollerItem
              v-for="item in chat.pendingInputs"
              :key="item.client_message_id"
              :message-id="item.client_message_id"
              aria-live="polite"
            >
              <UserMessage :text="item.content" :files="item.attachments" :skills="item.skill_names" :skill-titles="skillTitles">
                <span>{{ item.awaiting_response ? '已保存，尚未收到模型回应' : '已保存，待处理' }}</span>
                <template v-if="!chat.busy && !chat.pending">
                  <Button size="sm" variant="outline" :disabled="!!chat.inputAction || !!chat.outgoing.length || chat.syncFailed" @click="chat.resolveInput(item, 'continue')">继续处理</Button>
                  <Button size="sm" variant="ghost" :disabled="!!chat.inputAction || !!chat.outgoing.length || chat.syncFailed" @click="chat.resolveInput(item, 'discard')">放弃</Button>
                </template>
              </UserMessage>
            </MessageScrollerItem>

            <MessageScrollerItem
              v-for="item in chat.outgoing"
              :key="item.id"
              :message-id="item.id"
              aria-live="polite"
            >
              <UserMessage :text="item.text" :files="item.files" :skills="item.skills" :skill-titles="skillTitles">
                <span v-if="item.state === 'waiting'">等上一条确认后发送</span>
                <span v-else-if="item.state === 'sending'">发送中…</span>
                <span v-else-if="item.state === 'checking'">正在核对收件状态…</span>
                <template v-else>
                  <span class="text-destructive wrap-anywhere">{{ item.error }}</span>
                  <Button size="sm" variant="outline" @click="chat.retry(item)">{{ item.state === 'unknown' ? '核对状态' : '重试发送' }}</Button>
                  <Button size="sm" variant="ghost" @click="chat.dismiss(item)">移除本地副本</Button>
                </template>
              </UserMessage>
            </MessageScrollerItem>
          </MessageScrollerContent>
        </MessageScrollerViewport>
        <MessageScrollerButton aria-label="回到最新消息" />
      </MessageScroller>
    </MessageScrollerProvider>

    <div
      class="mx-auto flex w-full max-w-[52rem] shrink-0 flex-col gap-3 px-4 sm:px-8"
      :class="isEmpty ? 'my-auto py-8' : 'pt-2 pb-4 sm:pb-6'"
    >
      <Empty v-if="isEmpty" class="p-0 pb-3">
        <EmptyHeader>
          <EmptyMedia variant="icon"><MessageCircleDashedIcon /></EmptyMedia>
          <EmptyTitle><h2>想让 {{ agentName }} 做什么？</h2></EmptyTitle>
          <EmptyDescription v-if="sessions.backendOnline === false">暂时无法连接 Valet 服务</EmptyDescription>
        </EmptyHeader>
        <Button v-if="sessions.backendOnline === false" variant="outline" @click="loadChatOptions">重新连接</Button>
        <Button v-else-if="sessions.llmConfigured === false" as-child>
          <RouterLink to="/settings/model">去配置模型</RouterLink>
        </Button>
      </Empty>
      <ModelSetupNotice v-else-if="sessions.llmConfigured === false" />
      <div v-if="sessionId && chat.syncFailed" role="status" class="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
        暂时无法核对会话状态
        <Button size="sm" variant="outline" :disabled="chat.loading" @click="chat.open(sessionId)">重新加载</Button>
      </div>

      <div v-if="sessionId && chat.sessionId === sessionId && chat.outputs.length" aria-label="输出文件" class="flex max-h-32 flex-wrap gap-2 overflow-auto p-0.5">
        <ChatAttachment
          v-for="file in chat.outputs"
          :key="file.path"
          :file="file"
          :download-url="'/api/sessions/' + sessionId + '/files/content?path=' + encodeURIComponent(file.path)"
        />
      </div>
      <p v-if="chat.outgoing.length" class="text-right text-xs text-muted-foreground">未确认的内容仅在本页保留，请勿刷新或关闭。</p>
      <Composer
        :key="sessionId ?? 'new'"
        v-if="!isEmpty || modelReady"
        ref="composer"
        v-model="input"
        :hero="isEmpty"
        :busy="chat.busy"
        :config-pending="savingConfig || !agentConfig"
        :disabled="!modelReady || chat.loading || !!chat.inputAction || chat.syncFailed"
        :model="agentConfig?.model"
        :models="models"
        :effort="agentConfig?.thinking_effort"
        :allow-images="agentConfig?.image_input === true"
        :skills="catalogSkills"
        :context="contextEstimate"
        :permission="chat.permissionMode"
        :preview-text="previewPrompt"
        :placeholder="isEmpty ? '输入任务，或输入 / 选择技能…' : composerPlaceholder"
        @update:permission="chat.permissionMode = $event"
        @update:model="patchConfig({ model: $event })"
        @update:effort="patchConfig({ thinking_effort: $event as AgentConfig['thinking_effort'] })"
        @submit="submit"
        @stop="chat.cancel"
      />
      <div v-if="isEmpty && modelReady" class="flex flex-wrap justify-center gap-2 pt-1">
        <Button
          v-for="probe in PROBES"
          :key="probe.label"
          variant="outline"
          size="sm"
          @mouseenter="previewProbe(probe.prompt)"
          @mouseleave="clearProbePreview"
          @focus="previewProbe(probe.prompt)"
          @blur="clearProbePreview"
          @click="useProbe(probe.prompt)"
        >
          <component :is="probe.icon" />{{ probe.label }}
        </Button>
      </div>
    </div>
  </div>

  <TraceDrawer v-model:open="traceOpen" :run-id="traceRunId ?? chat.activeRunId ?? latestRunId" :live-run-id="chat.activeRunId" />
</template>
