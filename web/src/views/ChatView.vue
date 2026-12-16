<script setup lang="ts">
import {
  ActivityIcon,
  CircleAlertIcon,
  FileTextIcon,
  FolderTreeIcon,
  GitPullRequestIcon,
  PanelRightIcon,
} from '@lucide/vue'
import { useEventListener, useMediaQuery } from '@vueuse/core'
import { storeToRefs } from 'pinia'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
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
import WorkspacePanel from '@/components/WorkspacePanel.vue'
import { useSidebar } from '@/components/ui/sidebar'
import { Button } from '@/components/ui/button'
import { Marker, MarkerContent, MarkerIcon } from '@/components/ui/marker'
import { Message, MessageContent, MessageFooter } from '@/components/ui/message'
import {
  MessageScroller, MessageScrollerButton, MessageScrollerContent,
  MessageScrollerItem, MessageScrollerProvider, MessageScrollerViewport,
} from '@/components/ui/message-scroller'
import { Spinner } from '@/components/ui/spinner'
import UserMessage from '@/components/UserMessage.vue'
import { useOpenSettings } from '@/composables/useSettings'
import { api, ApiError } from '@/lib/api'
import { groupMessages, type RunGroup } from '@/lib/chatTurns'
import { canSuggest } from '@/lib/composerState'
import { STOP_REASON_LABELS } from '@/lib/format'
import { composing } from '@/lib/shortcuts'
import { effortLabel } from '@/lib/modelConfig'
import { NEW_SESSION_KEY, activeTab } from '@/lib/workspaceTabs'
import type { AgentConfig, Attachment, Message as ChatMessage, ToolInfo, WriteReceipt } from '@/lib/types'
import { useAgentConfigStore } from '@/stores/agentConfig'
import { useChatStore } from '@/stores/chat'
import { useSessionsStore } from '@/stores/sessions'
import { useWorkspaceTabsStore } from '@/stores/workspaceTabs'

const route = useRoute()
const router = useRouter()
const chat = useChatStore()
const sessions = useSessionsStore()

const openSettings = useOpenSettings()
const settings = useAgentConfigStore()
const { config: agentConfig, saving: savingConfig, providers } = storeToRefs(settings)
const tools = ref<ToolInfo[]>([])
const catalogSkills = ref<{ name: string; title: string; description: string; source?: string; installed?: boolean }[]>([])
const provider = computed(() => providers.value.find(item => item.id === agentConfig.value?.provider))
const activeConfig = computed(() => chat.activeRunId ? chat.runsById[chat.activeRunId]?.config_snapshot : null)
const differentDefault = computed(() => {
  const active = activeConfig.value
  const next = agentConfig.value
  return active && next && (active.provider !== next.provider || active.model !== next.model ||
    active.thinking_effort !== next.thinking_effort)
})
const composer = ref<InstanceType<typeof Composer>>()
const loadingOptions = ref(true)
const optionsFailed = ref(false)
const { temporarilyCollapsed, open: sidebarOpen, openMobile } = useSidebar()
const twoColumns = useMediaQuery('(680px <= width < 944px)')
const stacked = useMediaQuery('(width < 680px)')
const history = ref<InstanceType<typeof MessageScrollerProvider>>()
const tabs = useWorkspaceTabsStore()
const agentName = computed(() => sessions.agentName)
const modelReady = computed(() => sessions.llmConfigured === true && sessions.backendOnline === true && !!agentConfig.value)

const meetingPrompt = '把这份会议记录整理成行动清单，标明负责人和截止日期，按时间排序。'
const suggestions = [
  { icon: GitPullRequestIcon, label: '检查最近改动', prompt: '帮我检查最近两次代码改动，指出可能影响使用的问题。先不要改代码。' },
  { icon: FileTextIcon, label: '整理会议纪要', prompt: meetingPrompt },
  { icon: FolderTreeIcon, label: '了解项目结构', prompt: '帮我梳理当前项目的目录结构，说明各模块的用途和主要调用关系。' },
]

const composerPlaceholder = computed(() => {
  if (chat.pending) return '提出其他要求…'
  if (chat.busy) return '补充要求，按 Enter 追加到本轮…'
  return `给 ${agentName.value} 发消息…`
})

const sessionId = computed(() => (route.params.id as string | undefined) ?? null)
const sessionKey = computed(() => sessionId.value ?? NEW_SESSION_KEY)
const panel = computed(() => tabs.panelFor(sessionKey.value))
const panelOpen = computed(() => panel.value.open)
const activeRunTabId = computed(() => {
  const tab = activeTab(panel.value)
  return tab?.kind === 'run' ? (tab.runId ?? null) : null
})
const conversationStyle = computed(() => {
  if (stacked.value || !panelOpen.value || panel.value.expanded || panel.value.width == null) return undefined
  return { gridTemplateColumns: `minmax(0, 1fr) min(${panel.value.width}px, 52%)` }
})
const input = ref(chat.draftFor(sessionId.value))
const title = computed(() => chat.recentSessions.find((s) => s.id === sessionId.value)?.title ?? '新对话')
const isEmpty = computed(() => !sessionId.value && chat.messages.length === 0)
const showSuggestions = computed(() =>
  isEmpty.value && modelReady.value && canSuggest(input.value.text, composer.value?.draftState),
)

watch(
  sessionId,
  (id) => {
    input.value = chat.draftFor(id)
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
  const config = activeConfig.value ?? agentConfig.value
  const limit = config?.max_input_tokens && config.max_input_tokens > 0 ? config.max_input_tokens : 131_072
  const system = charsToTokens(
    [config?.system_prompt ?? '', config?.thinking_effort && config.thinking_effort !== 'off' ? '思考过程必须使用简体中文，不要用英文展开推理。' : ''].join('\n'),
  )
  const enabled = new Set(config?.enabled_tools ?? [])
  const toolTokens = tools.value
    .filter((tool) => enabled.has(tool.name))
    .reduce((sum, tool) => sum + charsToTokens(`${tool.name}\n${tool.description}\n${JSON.stringify(tool.parameters)}`), 0)
  let messages = charsToTokens(input.value.text) + charsToTokens(chat.draft?.text ?? '') + charsToTokens(chat.thinking?.text ?? '')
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
  loadingOptions.value = true
  optionsFailed.value = false
  await sessions.checkHealth()
  if (!sessions.backendOnline || !sessions.llmConfigured) {
    loadingOptions.value = false
    return
  }
  if (sessions.listFailed) void sessions.refresh()
  const [cfg, list, installed, available] = await Promise.allSettled([
    settings.load(), settings.loadProviders(), api.listSkills(), api.listTools(),
  ])
  if (installed.status === 'fulfilled') {
    catalogSkills.value = installed.value.skills.filter(
      (skill) => skill.source === 'builtin' || skill.source === 'user' || skill.installed,
    )
  }
  if (available.status === 'fulfilled') tools.value = available.value
  optionsFailed.value = [cfg, list, installed, available].some(result => result.status === 'rejected')
  loadingOptions.value = false
}

onMounted(loadChatOptions)
// 从管理页按快捷键时，首页输入框可能还在等首次配置读取。
watch([() => chat.focusNewChat, loadingOptions, () => route.fullPath], ([requested, loading]) => {
  if (!requested) return
  if (route.name === 'home' && !route.query.settings && !document.querySelector('[role="dialog"], [role="menu"]')) {
    if (loading && !composer.value) return
    if (composer.value) composer.value.focus()
    else document.querySelector<HTMLElement>('.welcome-notice button')?.focus()
  }
  chat.focusNewChat = false
}, { flush: 'post' })
onBeforeUnmount(() => { chat.focusNewChat = false })

// 首次配置现在不会重新挂载聊天页，补齐此前跳过的技能、模型和工具。
watch(() => sessions.llmConfigured, (ready, previous) => {
  if (ready && previous === false && !loadingOptions.value) void loadChatOptions()
})

async function patchConfig(partial: Partial<AgentConfig>) {
  if (!agentConfig.value || savingConfig.value) return
  try {
    await settings.save(partial, agentConfig.value)
  } catch (error) {
    toast.error(error instanceof ApiError ? error.message : '设置保存失败，请重试')
  }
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

const groups = computed(() => groupMessages(chat.messages, chat.runsById))
const latestRunId = computed(() => chat.runs.at(-1)?.id ?? null)
const roundNumbers = computed(() => new Map(chat.runs.map((run, index) => [run.id, index + 1])))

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

function openRun(runId: string) {
  if (chat.runsById[runId]?.session_id !== sessionId.value) return
  tabs.openRun(sessionKey.value, runId, roundNumbers.value.get(runId) ?? 0)
}

function togglePanel() {
  tabs.toggle(sessionKey.value)
}

function collapsePanel(refocus = false) {
  tabs.collapse(sessionKey.value)
  if (refocus) {
    nextTick(() => document.querySelector<HTMLElement>('[data-panel-toggle]')?.focus({ preventScroll: true }))
  }
}

watch([panelOpen, twoColumns], ([open, narrow]) => {
  temporarilyCollapsed.value = open && narrow
})
// 收窄后保持被查看的回复可见。后续事件刷新不触发跳转，仍可自由上翻。
watch([activeRunTabId, panelOpen, stacked], ([id, open]) => {
  if (open && id && id !== latestRunId.value) history.value?.scrollToMessage('reply-' + id, { align: 'nearest' })
}, { flush: 'post' })
watch(() => panel.value.expanded, (expanded) => {
  if (expanded && activeRunTabId.value && activeRunTabId.value !== latestRunId.value) {
    history.value?.scrollToMessage('reply-' + activeRunTabId.value, { align: 'nearest' })
  }
})
watch(sidebarOpen, open => {
  if (open && twoColumns.value && panelOpen.value) tabs.collapse(sessionKey.value)
})
onBeforeUnmount(() => { temporarilyCollapsed.value = false })

useEventListener('keydown', event => {
  if (event.key !== 'Escape' || !panelOpen.value || event.defaultPrevented || composing(event) ||
      event.repeat || openMobile.value || route.query.settings ||
      document.querySelector('[role="dialog"], [role="alertdialog"], [role="menu"], [role="listbox"]')) return
  event.preventDefault()
  if (panel.value.expanded) tabs.setExpanded(sessionKey.value, false)
  else collapsePanel(true)
})

const skillTitles = computed(() => new Map(catalogSkills.value.map(skill => [skill.name, skill.title])))

async function submit(text?: string, files: (File | Attachment)[] = [], skills: string[] = []) {
  if (!modelReady.value) {
    void openSettings('setup')
    return
  }
  // 重新执行历史消息时保留当前编辑内容。
  const sending = text === undefined ? chat.sendDraft(input.value) : chat.send(text, files, skills)
  if (!sending) return
  if (!sessionId.value && chat.sessionId) {
    const id = chat.sessionId
    // 首发建立会话后，右侧栏标签跟随到真实会话，不留在临时键下。
    tabs.migrate(NEW_SESSION_KEY, id)
    await router.replace(`/c/${id}`)
    await nextTick()
    if (sessionId.value === id) composer.value?.focus()
  }
  await sending
}

function applySuggestion(prompt: string) {
  // 键盘激活或排队的点击也必须重新检查此刻的草稿。
  if (!showSuggestions.value) return
  input.value.text = prompt
  nextTick(() => composer.value?.focus())
}
</script>

<template>
  <div class="conversation" :class="{ split: panelOpen, expanded: panelOpen && panel.expanded }" :style="conversationStyle">
    <section class="flex min-h-0 min-w-0 flex-col" aria-label="主对话">
      <PageHeader :title="isEmpty ? undefined : title" :home-label="agentName">
        <template #actions>
          <Button
            variant="ghost" size="icon-sm" class="text-muted-foreground" data-panel-toggle
            :aria-expanded="panelOpen" :aria-label="panelOpen ? '收起右侧栏' : '打开右侧栏'"
            :title="panelOpen ? '收起右侧栏' : '打开右侧栏'"
            @mousedown.prevent @click="togglePanel">
            <PanelRightIcon />
          </Button>
        </template>
      </PageHeader>

      <div class="chat-column flex min-h-0 flex-1 flex-col" :class="isEmpty && 'overflow-y-auto'">
        <MessageScrollerProvider v-if="!isEmpty" ref="history" :key="sessionId ?? 'new'" auto-scroll default-scroll-position="end">
          <MessageScroller class="flex-1">
            <MessageScrollerViewport>
              <MessageScrollerContent
                aria-label="聊天记录"
                :aria-busy="chat.busy || chat.loading"
                class="chat-measure mx-auto gap-5 py-5"
              >
                <div v-if="chat.loading" class="flex items-center justify-center gap-2 py-6 text-sm text-muted-foreground">
                  <Spinner />正在加载对话…
                </div>
                <template v-for="group in groups" :key="group.key">
                  <MessageScrollerItem
                    v-for="(user, index) in group.users"
                    :key="user.id"
                    :message-id="user.id"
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
                    <Message :aria-label="agentName + ' 的回复'" :data-run-id="group.run?.id">
                      <MessageContent class="gap-3">
                        <RunActivity
                          v-if="group.run"
                          :working="isWorking(group)"
                          :has-body="hasActivityBody(group)"
                          :tool-calls="group.run.tool_calls"
                          :tool-warning="group.toolWarning"
                          :status="group.run.status"
                          :started-at="group.run.started_at"
                          :ended-at="group.run.ended_at"
                          :duration-ms="group.run.duration_ms"
                        >
                          <template #actions>
                            <Button variant="ghost" size="xs" class="shrink-0 text-muted-foreground"
                              :aria-expanded="panelOpen && activeRunTabId === group.run.id"
                              :aria-label="'第 ' + roundNumbers.get(group.run.id) + ' 轮详情'"
                              :aria-controls="panelOpen && activeRunTabId === group.run.id ? 'tab-content-run:' + group.run.id : undefined"
                              @mousedown.prevent @click="openRun(group.run.id)">
                              <ActivityIcon />本轮详情
                            </Button>
                          </template>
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
                          :disabled="chat.busy || chat.deciding || !!chat.outgoing.length || chat.syncFailed"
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
                    <span>{{ item.awaiting_response ? '已收件，尚未收到模型回应' : '已收件，待处理' }}</span>
                    <template v-if="!chat.busy && !chat.pending">
                      <span class="basis-full text-right">继续会另开一轮处理这条消息。</span>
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
          class="chat-measure mx-auto flex shrink-0 flex-col"
          :class="isEmpty ? 'welcome my-auto' : 'chat-input gap-2 pt-2 pb-4 sm:pb-5'"
        >
          <div v-if="isEmpty" class="welcome-title">
            <span aria-hidden="true" class="valet-mark" />
            <h1>今天想做点什么？</h1>
          </div>
          <div v-if="loadingOptions && !modelReady" class="welcome-notice" role="status">
            <Spinner /> 正在加载对话…
          </div>
          <div v-else-if="sessions.backendOnline === false" class="welcome-notice" role="status">
            暂时无法连接 {{ agentName }} 服务
            <Button variant="outline" size="sm" @click="loadChatOptions">重新连接</Button>
          </div>
          <template v-else-if="sessions.llmConfigured === false">
            <div v-if="isEmpty" class="welcome-notice flex-col" role="status">
              配置模型后即可开始对话
              <Button data-settings-trigger="setup" @click="openSettings('setup')">去配置模型</Button>
            </div>
            <ModelSetupNotice v-else />
          </template>
          <div v-else-if="optionsFailed" role="status" class="welcome-notice mb-2">
            {{ agentConfig ? '部分对话选项加载失败' : '模型配置加载失败' }}
            <Button variant="outline" size="sm" @click="loadChatOptions">重新加载</Button>
          </div>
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
          <p v-if="differentDefault && activeConfig" role="status" class="text-xs leading-5 text-muted-foreground wrap-anywhere">
            本轮继续使用 {{ activeConfig.provider }} / {{ activeConfig.model }}（思考强度{{ effortLabel(activeConfig.thinking_effort) }}）。新设置从下一轮生效。
          </p>
          <p v-if="chat.pending" id="approval-consequence" role="status" class="flex items-center gap-1.5 px-1 text-xs leading-5 text-amber-800 dark:text-amber-400">
            <CircleAlertIcon class="size-3.5 shrink-0" />
            {{ chat.deciding ? '正在提交审批决定…' : '发送新消息会取消上方待确认的操作。' }}
          </p>
          <p v-else-if="chat.stopping" role="status" class="px-1 text-xs text-muted-foreground">
            已请求停止，正在核对本轮结果…
          </p>
          <Composer
            :key="sessionId ?? 'new'"
            v-if="!isEmpty || modelReady"
            ref="composer"
            v-model="input.text"
            v-model:files="input.files"
            v-model:selected-skills="input.skills"
            :hero="isEmpty"
            :busy="chat.busy"
            :stopping="chat.stopping"
            :awaiting-approval="!!chat.pending"
            :config-pending="savingConfig || !agentConfig || chat.deciding"
            :disabled="!modelReady || chat.loading || !!chat.inputAction || chat.syncFailed"
            :model="agentConfig?.model"
            :provider="provider"
            :effort="agentConfig?.thinking_effort"
            :allow-images="(activeConfig ?? agentConfig)?.image_input === true"
            :skills="catalogSkills"
            :context="contextEstimate"
            :permission="chat.permissionMode"
            :permission-limit="chat.permissionLimit"
            :placeholder="isEmpty ? `给 ${agentName} 发消息，输入 / 选择技能` : composerPlaceholder"
            @update:permission="chat.permissionMode = $event"
            @update:model="patchConfig({ model: $event })"
            @update:effort="patchConfig({ thinking_effort: $event })"
            @submit="submit"
            @stop="chat.cancel"
          />
          <div v-if="isEmpty && modelReady" class="welcome-suggestions">
            <template v-if="showSuggestions">
              <Button
                v-for="item in suggestions" :key="item.label" type="button" variant="ghost"
                @click="applySuggestion(item.prompt)"
              >
                <component :is="item.icon" />{{ item.label }}
              </Button>
            </template>
            <p v-else-if="input.text === meetingPrompt && !composer?.draftState.hasAttachments" role="status" class="text-center text-xs text-muted-foreground">
              点击加号添加会议记录，或直接粘贴原文
            </p>
          </div>
        </div>
      </div>
    </section>
    <WorkspacePanel v-if="panelOpen" :key="sessionKey" :session-key="sessionKey" @collapse="collapsePanel(true)" />
  </div>
</template>

<style scoped>
.conversation {
  display: grid;
  grid-template: minmax(0, 1fr) / minmax(0, 1fr);
  flex: 1;
  min-height: 0;
  min-width: 0;
}
.conversation.split {
  grid-template-columns: minmax(0, 1fr) min(52%, max(376px, 44.4vw));
}
.conversation.expanded {
  grid-template-columns: minmax(min(315px, 48%), 35%) minmax(0, 1fr);
}
.conversation :deep(#workspace-panel) { border-left: 1px solid var(--border); }
.chat-input {
  max-height: max(110px, 65%);
  overflow-y: auto;
  /* 给输入框阴影留出空间。 */
  padding-inline: 10px;
  box-sizing: content-box;
}
@media (width < 680px) {
  .conversation.split { grid-template: minmax(0, 1fr) 43% / minmax(0, 1fr); }
  .conversation.expanded { grid-template-rows: minmax(min(210px, 56%), 34%) minmax(0, 1fr); }
  .conversation :deep(#workspace-panel) { border-left: none; border-top: 1px solid var(--border); }
}
@media (width < 680px) and (height < 500px) {
  .conversation.split { grid-template-rows: minmax(0, 1fr) 33%; }
  .conversation.expanded { grid-template-rows: minmax(0, 1fr) 45%; }
  .chat-input { padding-block: 4px; }
}
.chat-column {
  container: chat / inline-size;
}

.chat-measure {
  width: min(var(--workspace-measure), 100% - 54px);
}

.welcome {
  padding-block: 18px 95px;
}

.welcome-title {
  display: grid;
  justify-items: center;
  gap: 15px;
  margin-bottom: 25px;
  font-size: 27px;
  font-weight: 550;
  line-height: 1.35;
  letter-spacing: -0.8px;
}

.valet-mark {
  position: relative;
  width: 51px;
  height: 43px;
  filter: drop-shadow(0 3px 6px #2868ea12);
}

.valet-mark::before,
.valet-mark::after {
  content: "";
  position: absolute;
  inset-block: 1px;
  left: 9px;
  width: 17px;
  border-radius: 5px 2px 4px 5px;
  transform: skewX(24deg);
  background: linear-gradient(158deg, #9dd1ff, #6c9eff 35%, #3753cb 82%, #2a42a7);
}

.valet-mark::after {
  left: 25px;
  border-radius: 3px 5px 5px 2px;
  transform: skewX(-24deg);
  background: linear-gradient(145deg, #498dff, #3869ef 55%, #2f4ecc);
}

.welcome-notice,
.welcome-suggestions {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 14px;
  color: var(--workspace-muted);
}

.welcome-suggestions {
  /* 保留高度，输入第一字时输入框不跳动。 */
  min-height: 57px;
  gap: 7px;
}

.welcome-suggestions button {
  padding: 7px 12px;
  gap: 7px;
  border-radius: 18px;
  font-size: 13px;
  font-weight: 400;
}

.welcome-suggestions button:nth-child(1) svg { color: var(--workspace-action); }
.welcome-suggestions button:nth-child(2) svg { color: var(--workspace-success); }
.welcome-suggestions button:nth-child(3) svg { color: var(--workspace-violet); }

@container chat (max-width: 560px) {
  .chat-measure { width: calc(100% - 30px); }
  .welcome-title { font-size: 24px; }
  .valet-mark { scale: .91; }
  .welcome-suggestions { gap: 0; }
  .welcome-suggestions button { padding-inline: 6px; gap: 5px; font-size: 12px; }
}

@container chat (max-width: 365px) {
  .chat-measure { width: calc(100% - 20px); }
  .welcome-title { font-size: 23px; }
  .welcome-suggestions button svg { display: none; }
}

@media (pointer: coarse) {
  .welcome-suggestions button { min-height: 44px; }
}

@media (max-height: 520px) {
  .welcome { padding-block: 12px; }
  .welcome-title { margin-bottom: 16px; gap: 8px; font-size: 22px; }
  .valet-mark { display: none; }
}
</style>
