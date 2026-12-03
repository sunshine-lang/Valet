<script setup lang="ts">
import { ArrowUpIcon, LoaderCircleIcon, PlusIcon, SquareIcon, TerminalIcon, WrenchIcon } from '@lucide/vue'
import { computed, onMounted, ref, watch } from 'vue'
import { toast } from 'vue-sonner'
import MarkdownText from '@/components/MarkdownText.vue'
import { Avatar, AvatarFallback } from '@/components/ui/avatar'
import { Bubble, BubbleContent } from '@/components/ui/bubble'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Input } from '@/components/ui/input'
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupTextarea,
} from '@/components/ui/input-group'
import {
  Item,
  ItemActions,
  ItemContent,
  ItemDescription,
  ItemMedia,
  ItemTitle,
} from '@/components/ui/item'
import { Label } from '@/components/ui/label'
import { Marker, MarkerContent, MarkerIcon } from '@/components/ui/marker'
import { Message, MessageAvatar, MessageContent, MessageHeader } from '@/components/ui/message'
import {
  MessageScroller,
  MessageScrollerButton,
  MessageScrollerContent,
  MessageScrollerItem,
  MessageScrollerProvider,
  MessageScrollerViewport,
} from '@/components/ui/message-scroller'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Toaster } from '@/components/ui/sonner'
import {
  Trace,
  TraceCollapsible,
  TraceCollapsibleContent,
  TraceCollapsibleTrigger,
  TraceIcon,
  TraceLine,
  TraceTitle,
} from '@/components/ui/trace'
import { api } from '@/lib/api'
import * as direct from '@/lib/agui'
import type { AgentConfig, ChatSession, ProviderInfo } from '@/lib/types'
import { useTheme } from '@/composables/useTheme'
import { useChatStore } from '@/stores/chat'
import { useSessionsStore } from '@/stores/sessions'

const { isDark, toggle } = useTheme()

const SUGGESTIONS = [
  '请只回复“连接成功”',
  '请用 double_number 把 21 翻倍',
  '保存便签：明天检查构建',
]

const chat = useChatStore()
const sessions = useSessionsStore()
const threads = ref<ChatSession[]>([])
const draft = ref('')
const config = ref<AgentConfig | null>(null)
const providers = ref<ProviderInfo[]>([])
const settingsOpen = ref(false)
const saving = ref(false)
const apiKey = ref('')
const provider = ref('dashscope')
const apiBase = ref('')
const model = ref('')

const ready = computed(() => sessions.llmConfigured === true && sessions.backendOnline === true)
const currentProvider = computed(() => providers.value.find((item) => item.id === provider.value))
const modelChoices = computed(() => currentProvider.value?.models ?? [])
const modelLabel = computed(() => {
  const id = config.value?.model
  return modelChoices.value.find((item) => item.id === id)?.label || id || '选择模型'
})

const turns = computed(() => {
  const groups: { key: string; user: (typeof chat.messages)[number]; runId: string | null }[] = []
  for (const message of chat.messages) {
    if (message.role === 'user') groups.push({ key: message.id, user: message, runId: message.run_id })
  }
  return groups
})

function assistantText(runId: string | null) {
  return chat.messages
    .filter((message) => message.role === 'assistant' && message.run_id === runId && message.content)
    .map((message) => message.content)
    .join('\n\n')
}

function stepsFor(runId: string | null) {
  return runId ? chat.toolStepsByRun[runId] ?? [] : []
}

function preview(value: unknown) {
  if (value == null || value === '') return ''
  if (typeof value === 'string') return value
  try {
    return JSON.stringify(value, null, 2)
  } catch {
    return String(value)
  }
}

function syncUrl(id: string | null) {
  const next = id ? `/c/${id}` : '/'
  if (location.pathname !== next) history.replaceState({}, '', next)
}

async function loadThreads() {
  threads.value = await direct.agentRequest<ChatSession[]>('/threads')
}

async function loadConfig() {
  const [cfg, list] = await Promise.all([api.getAgentConfig(), api.listProviders()])
  config.value = cfg.config
  providers.value = list
  provider.value = cfg.config.provider
  apiBase.value = cfg.config.api_base
  model.value = cfg.config.model
}

async function chooseThread(id: string) {
  syncUrl(id)
  await chat.open(id)
}

function newChat() {
  chat.reset()
  syncUrl(null)
}

async function removeThread(id: string) {
  const thread = threads.value.find((item) => item.id === id)
  if (!window.confirm(`删除「${thread?.title || '新对话'}」？删除后无法恢复。`)) return
  await direct.agentRequest(`/threads/${id}`, { method: 'DELETE' })
  if (chat.sessionId === id) newChat()
  await loadThreads()
}

async function send(text = draft.value) {
  const content = text.trim()
  if (!content || !ready.value || chat.busy || chat.pending) return
  draft.value = ''
  await chat.send(content)
  syncUrl(chat.sessionId)
  await loadThreads()
}

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault()
    void send()
  }
}

async function pickModel(id: string) {
  if (!config.value) return
  const previous = config.value
  config.value = { ...previous, model: id }
  try {
    const saved = await api.updateAgentConfig({ ...config.value, api_key: '' })
    config.value = saved.config
    model.value = saved.config.model
  } catch (error) {
    config.value = previous
    toast.error(error instanceof Error ? error.message : '模型没有切换')
  }
}

async function saveSettings() {
  if (!config.value) return
  saving.value = true
  try {
    const saved = await api.updateAgentConfig({
      ...config.value,
      provider: provider.value,
      api_base: apiBase.value.trim(),
      model: model.value.trim(),
      api_key: apiKey.value.trim(),
    })
    config.value = saved.config
    apiKey.value = ''
    settingsOpen.value = false
    await sessions.checkHealth()
    toast.success('模型配置已保存')
  } catch (error) {
    toast.error(error instanceof Error ? error.message : '保存失败')
  } finally {
    saving.value = false
  }
}

watch(() => chat.busy, (busy) => {
  if (!busy) void loadThreads()
})

onMounted(async () => {
  await sessions.checkHealth()
  await Promise.all([loadThreads().catch(() => undefined), loadConfig().catch(() => undefined)])
  const id = location.pathname.match(/^\/c\/(ag-[^/]+)/)?.[1]
  if (id) await chat.open(id)
})
</script>

<template>
  <div class="flex h-dvh bg-background text-foreground">
    <aside class="flex w-64 shrink-0 flex-col border-r">
      <div class="flex h-14 items-center px-3">
        <Button class="w-full" variant="outline" @click="newChat">
          <PlusIcon />
          新对话
        </Button>
      </div>
      <div class="min-h-0 flex-1 space-y-1 overflow-y-auto px-2 pb-3">
        <div v-for="thread in threads" :key="thread.id" class="group flex items-center gap-1">
          <button
            type="button"
            class="min-w-0 flex-1 truncate rounded-md px-2 py-1.5 text-left text-sm hover:bg-muted"
            :class="chat.sessionId === thread.id && 'bg-muted font-medium'"
            @click="chooseThread(thread.id)"
          >
            {{ thread.title || '新对话' }}
          </button>
          <Button
            variant="ghost"
            size="icon-sm"
            class="opacity-0 group-hover:opacity-100"
            aria-label="删除对话"
            @click="removeThread(thread.id)"
          >
            ×
          </Button>
        </div>
      </div>
    </aside>

    <main class="flex min-w-0 flex-1 flex-col">
      <header class="flex h-14 items-center gap-2 border-b px-4">
        <span class="text-sm font-medium">Deep Agents</span>
        <DropdownMenu>
          <DropdownMenuTrigger as-child>
            <Button variant="outline" size="sm" :disabled="!config">{{ modelLabel }}</Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start" class="max-h-80 overflow-y-auto">
            <DropdownMenuItem
              v-for="item in modelChoices"
              :key="item.id"
              @click="pickModel(item.id)"
            >
              {{ item.label }}
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
        <Button variant="ghost" size="sm" class="ml-auto" @click="toggle">{{ isDark ? '浅色' : '深色' }}</Button>
        <Button v-if="turns.length" variant="outline" size="sm" @click="settingsOpen = true">配置模型</Button>
      </header>

      <MessageScrollerProvider auto-scroll>
        <div class="min-h-0 flex-1">
          <MessageScroller class="h-full">
            <MessageScrollerViewport>
              <MessageScrollerContent
                class="mx-auto flex w-full max-w-5xl flex-col gap-6 px-4 py-8 md:px-8"
                :class="!turns.length && 'justify-center'"
              >
                <div v-if="!turns.length && !chat.loading" class="grid items-center gap-8 md:grid-cols-2">
                  <div>
                    <h1 class="text-4xl font-semibold leading-[1.1] tracking-tight">想让 Valet 做什么？</h1>
                    <p class="mt-3 max-w-[36ch] text-sm leading-relaxed text-muted-foreground">
                      把任务交给 Deep Agents。需要动手时，会停在这里等你批准。
                    </p>
                    <Button v-if="!ready" class="mt-6" @click="settingsOpen = true">配置模型</Button>
                    <div v-else class="mt-6 flex flex-col items-start gap-2">
                      <button
                        v-for="prompt in SUGGESTIONS"
                        :key="prompt"
                        type="button"
                        class="text-left text-sm text-foreground underline-offset-4 hover:underline"
                        @click="send(prompt)"
                      >
                        {{ prompt }}
                      </button>
                    </div>
                  </div>
                  <img
                    src="/lab-banner.jpg"
                    alt="窗边桌上的一张白纸和一支黑笔"
                    width="1280"
                    height="720"
                    class="lab-banner aspect-video w-full rounded-xl object-cover"
                  />
                </div>

                <MessageScrollerItem
                  v-for="turn in turns"
                  :key="turn.key"
                  :message-id="turn.key"
                  class="mx-auto w-full max-w-3xl"
                  scroll-anchor
                >
                  <div class="flex flex-col gap-4">
                    <Message align="end">
                      <MessageContent>
                        <Bubble align="end" variant="muted">
                          <BubbleContent class="whitespace-pre-wrap wrap-anywhere">{{ turn.user.content }}</BubbleContent>
                        </Bubble>
                      </MessageContent>
                    </Message>
                    <Message>
                      <MessageAvatar>
                        <Avatar>
                          <AvatarFallback>V</AvatarFallback>
                        </Avatar>
                      </MessageAvatar>
                      <MessageContent class="gap-3">
                        <MessageHeader>Valet</MessageHeader>
                        <Trace v-for="step in stepsFor(turn.runId)" :key="step.id">
                          <TraceCollapsible v-if="preview(step.output) || preview(step.input)">
                            <TraceCollapsibleTrigger>
                              <TraceLine :status="step.status === 'running' ? 'running' : step.status === 'error' || step.status === 'rejected' ? 'error' : undefined">
                                <TraceIcon>
                                  <LoaderCircleIcon v-if="step.status === 'running'" class="animate-spin" />
                                  <WrenchIcon v-else />
                                </TraceIcon>
                                <TraceTitle>{{ step.name }}</TraceTitle>
                              </TraceLine>
                            </TraceCollapsibleTrigger>
                            <TraceCollapsibleContent>
                              <pre class="overflow-x-auto whitespace-pre-wrap text-xs">{{ preview(step.output || step.input) }}</pre>
                            </TraceCollapsibleContent>
                          </TraceCollapsible>
                          <TraceLine v-else :status="step.status === 'running' ? 'running' : undefined">
                            <TraceIcon><TerminalIcon /></TraceIcon>
                            <TraceTitle>{{ step.name }}</TraceTitle>
                          </TraceLine>
                        </Trace>
                        <Item v-if="chat.pending && chat.pending.run_id === turn.runId" variant="outline" size="sm">
                          <ItemMedia variant="icon"><TerminalIcon /></ItemMedia>
                          <ItemContent>
                            <ItemTitle>执行 {{ chat.pending.tool_name }}？</ItemTitle>
                            <ItemDescription>{{ preview(chat.pending.arguments) }}</ItemDescription>
                          </ItemContent>
                          <ItemActions>
                            <Button size="sm" variant="outline" @click="chat.confirm('reject')">拒绝</Button>
                            <Button size="sm" @click="chat.confirm('once')">批准</Button>
                          </ItemActions>
                        </Item>
                        <Bubble v-if="assistantText(turn.runId) || (chat.draft && chat.draft.runId === turn.runId)" variant="muted">
                          <BubbleContent>
                            <MarkdownText :source="assistantText(turn.runId) || chat.draft?.text || ''" :streaming="chat.draft?.runId === turn.runId" />
                          </BubbleContent>
                        </Bubble>
                        <Marker v-else-if="chat.busy && chat.activeRunId === turn.runId" role="status">
                          <MarkerIcon><LoaderCircleIcon class="animate-spin" /></MarkerIcon>
                          <MarkerContent>正在处理</MarkerContent>
                        </Marker>
                      </MessageContent>
                    </Message>
                  </div>
                </MessageScrollerItem>
              </MessageScrollerContent>
            </MessageScrollerViewport>
            <MessageScrollerButton />
          </MessageScroller>
        </div>
      </MessageScrollerProvider>

      <form class="mx-auto w-full max-w-3xl px-4 pb-4" @submit.prevent="send()">
        <InputGroup>
          <InputGroupTextarea
            v-model="draft"
            :placeholder="ready ? '给 Valet 发消息' : '配置模型后即可开始'"
            :disabled="!ready || chat.busy || !!chat.pending"
            class="min-h-16 p-3"
            @keydown="onKeydown"
          />
          <InputGroupAddon align="block-end">
            <InputGroupButton
              v-if="chat.busy"
              type="button"
              variant="outline"
              size="icon-sm"
              class="ml-auto rounded-full"
              aria-label="停止"
              @click="chat.cancel()"
            >
              <SquareIcon />
            </InputGroupButton>
            <InputGroupButton
              v-else
              type="submit"
              size="icon-sm"
              class="ml-auto rounded-full"
              :disabled="!ready || !draft.trim() || !!chat.pending"
              aria-label="发送"
            >
              <ArrowUpIcon />
            </InputGroupButton>
          </InputGroupAddon>
        </InputGroup>
      </form>
    </main>

    <Dialog v-model:open="settingsOpen">
      <DialogContent>
        <DialogHeader>
          <DialogTitle>配置模型</DialogTitle>
          <DialogDescription>填写供应商、接口地址和 API Key。密钥只保存在实验后端。</DialogDescription>
        </DialogHeader>
        <div class="space-y-3">
          <div class="space-y-1.5">
            <Label>供应商</Label>
            <Select v-model="provider">
              <SelectTrigger class="w-full"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem v-for="item in providers" :key="item.id" :value="item.id">{{ item.name }}</SelectItem>
              </SelectContent>
            </Select>
          </div>
          <div class="space-y-1.5">
            <Label for="lab-base">接口地址</Label>
            <Input id="lab-base" v-model="apiBase" />
          </div>
          <div class="space-y-1.5">
            <Label for="lab-key">API Key</Label>
            <Input id="lab-key" v-model="apiKey" type="password" autocomplete="off" placeholder="留空则保留已保存的密钥" />
          </div>
          <div class="space-y-1.5">
            <Label>模型</Label>
            <Select v-model="model">
              <SelectTrigger class="w-full"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem v-for="item in modelChoices" :key="item.id" :value="item.id">{{ item.label }}</SelectItem>
              </SelectContent>
            </Select>
          </div>
        </div>
        <DialogFooter>
          <Button :disabled="saving" @click="saveSettings">保存</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
    <Toaster position="top-center" />
  </div>
</template>

<style scoped>
@media (prefers-reduced-motion: no-preference) {
  .lab-banner {
    animation: lab-banner-in 0.6s cubic-bezier(0.16, 1, 0.3, 1);
  }
}

@keyframes lab-banner-in {
  from {
    opacity: 0;
    transform: translateY(12px);
  }
  to {
    opacity: 1;
    transform: none;
  }
}
</style>
