<script setup lang="ts">
import {
  CalendarClockIcon,
  CalendarIcon,
  ClapperboardIcon,
  FileTextIcon,
  HeartPulseIcon,
  HelpCircleIcon,
  HistoryIcon,
  ImageIcon,
  LanguagesIcon,
  MoonIcon,
  NewspaperIcon,
  PhoneIcon,
  PlusIcon,
  Trash2Icon,
} from '@lucide/vue'
import { onMounted, ref, type Component } from 'vue'
import { toast } from 'vue-sonner'
import ManagementPage from '@/components/ManagementPage.vue'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Switch } from '@/components/ui/switch'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Textarea } from '@/components/ui/textarea'
import { api, ApiError } from '@/lib/api'
import type { ScheduledTask } from '@/lib/types'

type Repeat = ScheduledTask['repeat']
type Effort = ScheduledTask['effort']
type TaskInput = Parameters<typeof api.createSchedule>[0]

const repeats: { id: Repeat; label: string }[] = [
  { id: 'interval', label: '间隔' },
  { id: 'once', label: '单次' },
  { id: 'daily', label: '每天' },
  { id: 'weekly', label: '每周' },
  { id: 'biweekly', label: '每双周' },
  { id: 'monthly', label: '每月' },
  { id: 'yearly', label: '每年' },
]
const efforts: { id: Effort; label: string }[] = [
  { id: 'off', label: '关闭' },
  { id: 'low', label: '快速' },
  { id: 'medium', label: '中' },
  { id: 'high', label: '高' },
  { id: 'max', label: '极高' },
]
const weekdays = ['一', '二', '三', '四', '五', '六', '日']

const templates: { icon: Component; name: string; prompt: string; repeat: Repeat; hour: number; minute: number; weekday?: number }[] = [
  { icon: NewspaperIcon, name: '每日 AI 新闻推送', prompt: '关注当天 AI 领域的重要动态，侧重 AI coding。用简体中文整理 5 条，每条写清发生了什么、为什么值得看。', repeat: 'daily', hour: 8, minute: 30 },
  { icon: LanguagesIcon, name: '每日 5 个英语单词', prompt: '每天推荐 5 个高频实用英语单词，包含词义、例句和一句记忆提示。', repeat: 'daily', hour: 8, minute: 0 },
  { icon: MoonIcon, name: '每日儿童睡前故事', prompt: '生成 3–5 分钟可读的温和睡前故事，情节完整，适合小朋友听，不要吓人。', repeat: 'daily', hour: 20, minute: 30 },
  { icon: FileTextIcon, name: '每周工作周报', prompt: '每周五汇总仓库 PR 与 Issue 进展，输出关键变更、风险和需要跟进的事项。', repeat: 'weekly', hour: 17, minute: 0, weekday: 4 },
  { icon: ClapperboardIcon, name: '经典电影推荐', prompt: '推荐一部高分经典电影，简要介绍剧情梗概、亮点和适合什么心情看。不要剧透结局。', repeat: 'weekly', hour: 19, minute: 0, weekday: 5 },
  { icon: HistoryIcon, name: '历史上的今天', prompt: '从科技、电影、音乐等领域挑选一件“今天发生过”的事，讲清楚时间、人物和后来的影响。', repeat: 'daily', hour: 9, minute: 0 },
  { icon: HelpCircleIcon, name: '每日一个为什么', prompt: '每天提出一个有趣问题，先提问再解答，语气轻松，控制在三四段。', repeat: 'daily', hour: 12, minute: 30 },
  { icon: PhoneIcon, name: '父母联系提醒', prompt: '每周日 10:00 提醒你给家人打电话或发消息，给一句可以开口的话。', repeat: 'weekly', hour: 10, minute: 0, weekday: 6 },
  { icon: HeartPulseIcon, name: '体检预约提醒', prompt: '在指定日期提醒你确认体检时间、空腹要求和需要携带的材料。', repeat: 'once', hour: 9, minute: 0 },
  { icon: HelpCircleIcon, name: '面试准备提醒', prompt: '工作日每 2 小时提醒你复习大模型面试内容，每次只问一个问题并给出参考答案。', repeat: 'interval', hour: 9, minute: 0 },
  { icon: CalendarIcon, name: '会议前准备', prompt: '在会议开始前提醒你整理议题、目标、待确认问题和需要提前看的材料。', repeat: 'weekly', hour: 9, minute: 30, weekday: 0 },
  { icon: ImageIcon, name: '可爱萌宠手机壁纸', prompt: '随机从 7 种不同风格中挑选一种，写一段可直接用来生成萌宠手机壁纸的画面描述。', repeat: 'weekly', hour: 18, minute: 0, weekday: 2 },
]

const tasks = ref<ScheduledTask[]>([])
const tab = ref('tasks')
const loading = ref(true)
const loadFailed = ref(false)
const saving = ref(false)
const dialogOpen = ref(false)
const editingId = ref<string | null>(null)
const deleting = ref<ScheduledTask | null>(null)
const draft = ref<TaskInput>(blankDraft())
const time = ref('')
let opener: HTMLElement | null = null

function digits(value: number) {
  return String(value).padStart(2, '0')
}

function isoDate(date: Date) {
  return `${date.getFullYear()}-${digits(date.getMonth() + 1)}-${digits(date.getDate())}`
}

function blankDraft(): TaskInput {
  const now = new Date()
  const weekday = (now.getDay() + 6) % 7
  return {
    name: '',
    prompt: '',
    effort: 'low',
    repeat: 'daily',
    interval_minutes: 60,
    hour: 9,
    minute: 0,
    second: 0,
    weekday,
    weekdays: [weekday],
    month_day: now.getDate(),
    month: now.getMonth() + 1,
    once_on: isoDate(now),
    valid_from: null,
    valid_until: null,
    enabled: true,
  }
}

function editableFields(task: ScheduledTask): TaskInput {
  const { id, next_run_at, last_run_at, last_session_id, created_at, ...input } = task
  return {
    ...input,
    second: task.second ?? 0,
    weekdays: task.weekdays?.length ? [...task.weekdays] : [task.weekday],
  }
}

function clockText(task: TaskInput) {
  const clock = `${digits(task.hour)}:${digits(task.minute)}`
  return task.second ? `${clock}:${digits(task.second)}` : clock
}

function intervalText(minutes: number) {
  return minutes % 60 === 0 ? `${minutes / 60} 小时` : `${minutes} 分钟`
}

function scheduleText(task: ScheduledTask) {
  const clock = clockText(task)
  if (task.repeat === 'interval') return `每隔 ${intervalText(task.interval_minutes)}`
  if (task.repeat === 'once') return `单次 ${task.once_on?.replaceAll('-', '/') ?? ''} ${clock}`
  if (task.repeat === 'daily') return `每天 ${clock}`
  if (task.repeat === 'monthly') return `每月 ${task.month_day}日 ${clock}`
  if (task.repeat === 'yearly') return `每年 ${task.month}月${task.month_day}日 ${clock}`
  const days = task.weekdays?.length ? [...task.weekdays] : [task.weekday]
  const names = days.sort((a, b) => a - b).map((day) => weekdays[day]).join('、')
  return `${task.repeat === 'weekly' ? '每周' : '每双周'}${names} ${clock}`
}

function nextRun(task: ScheduledTask) {
  if (!task.enabled) return '已停用'
  if (!task.next_run_at) return '没有下次运行'
  const formatted = new Date(task.next_run_at).toLocaleString('zh-CN', {
    month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit',
  })
  return `下次运行 ${formatted}`
}

async function load() {
  loading.value = true
  loadFailed.value = false
  try {
    tasks.value = await api.listSchedules()
    tab.value = tasks.value.length ? 'tasks' : 'templates'
  } catch {
    loadFailed.value = true
  } finally {
    loading.value = false
  }
}

function openEditor(event: MouseEvent, source?: ScheduledTask | typeof templates[number]) {
  opener = event.currentTarget as HTMLElement
  const task = source && 'id' in source ? source : null
  editingId.value = task?.id ?? null
  const input = task ? editableFields(task) : blankDraft()
  if (source && 'icon' in source) {
    input.name = source.name
    input.prompt = source.prompt
    input.repeat = source.repeat
    input.hour = source.hour
    input.minute = source.minute
    if (source.weekday !== undefined) input.weekdays = [source.weekday]
  }
  input.once_on ||= isoDate(new Date())
  draft.value = input
  time.value = clockText(input)
  dialogOpen.value = true
}

function askDelete(event: MouseEvent, task: ScheduledTask) {
  opener = event.currentTarget as HTMLElement
  deleting.value = task
}

function returnFocus(event: Event) {
  event.preventDefault()
  const control = opener?.getClientRects().length ? opener : document.getElementById('schedule-new')
  control?.focus()
}

function toggleWeekday(index: number) {
  const selected = draft.value.weekdays
  if (!selected.includes(index)) selected.push(index)
  else if (selected.length > 1) selected.splice(selected.indexOf(index), 1)
}

async function save() {
  if (saving.value) return
  const input = draft.value
  if (!input.name.trim() || !input.prompt.trim()) {
    toast.error('请填写任务名称和提示词')
    return
  }
  const [hour, minute, second = 0] = time.value.split(':').map(Number)
  const once = input.repeat === 'once'
  const selected = [...input.weekdays].sort((a, b) => a - b)
  const body = {
    ...input,
    name: input.name.trim(),
    prompt: input.prompt.trim(),
    ...(input.repeat !== 'interval' && { hour, minute, second }),
    weekday: selected[0] ?? input.weekday,
    weekdays: selected,
    once_on: once ? input.once_on : null,
    valid_from: once ? null : input.valid_from || null,
    valid_until: once ? null : input.valid_until || null,
  }
  saving.value = true
  try {
    if (editingId.value) {
      const updated = await api.updateSchedule(editingId.value, body)
      replaceTask(updated)
    } else {
      const created = await api.createSchedule(body)
      tasks.value.unshift(created)
    }
    dialogOpen.value = false
    tab.value = 'tasks'
  } catch (error) {
    toast.error(error instanceof ApiError ? error.message : '保存失败')
  } finally {
    saving.value = false
  }
}

function replaceTask(updated: ScheduledTask) {
  tasks.value = tasks.value.map(task => task.id === updated.id ? updated : task)
}

async function toggleTask(task: ScheduledTask, enabled: boolean) {
  if (saving.value) return
  saving.value = true
  try {
    replaceTask(await api.updateSchedule(task.id, { ...editableFields(task), enabled }))
  } catch (error) {
    toast.error(error instanceof ApiError ? error.message : '更新失败')
  } finally {
    saving.value = false
  }
}

async function removeTask() {
  const task = deleting.value
  if (!task || saving.value) return
  saving.value = true
  try {
    await api.deleteSchedule(task.id)
    tasks.value = tasks.value.filter(item => item.id !== task.id)
    deleting.value = null
  } catch (error) {
    toast.error(error instanceof ApiError ? error.message : '删除失败')
  } finally {
    saving.value = false
  }
}

onMounted(load)
</script>

<template>
  <ManagementPage title="定时任务">
    <template #actions>
      <Button id="schedule-new" :disabled="loading || saving || loadFailed" @click="openEditor($event)">
        <PlusIcon />新建任务
      </Button>
    </template>

    <p v-if="loading" class="py-12 text-center text-sm text-muted-foreground" role="status">加载中…</p>
    <div v-else-if="loadFailed" class="flex flex-col items-center gap-3 py-12">
      <p role="alert" class="text-sm text-muted-foreground">定时任务加载失败</p>
      <Button variant="outline" @click="load">重新加载</Button>
    </div>
    <Tabs v-else v-model="tab" class="min-w-0 gap-6">
      <TabsList aria-label="定时任务分类">
        <TabsTrigger value="tasks">我的任务 {{ tasks.length }}</TabsTrigger>
        <TabsTrigger value="templates">任务模板</TabsTrigger>
      </TabsList>
      <TabsContent value="tasks">
        <div v-if="tasks.length" class="divide-y rounded-xl border">
          <article
            v-for="task in tasks"
            :key="task.id"
            class="grid grid-cols-[minmax(0,1fr)_auto_auto] items-center gap-x-3 gap-y-2 p-4 sm:grid-cols-[minmax(0,1fr)_auto_auto_auto] sm:px-5"
          >
            <button
              type="button"
              class="min-w-0 rounded-md text-left outline-offset-4 focus-visible:outline-ring"
              :disabled="saving"
              @click="openEditor($event, task)"
            >
              <span class="block truncate font-medium">{{ task.name }}</span>
              <span class="mt-1 block text-sm text-muted-foreground">
                {{ scheduleText(task) }}
                <template v-if="task.valid_from || task.valid_until">
                  · {{ task.valid_from || '…' }} 至 {{ task.valid_until || '长期' }}
                </template>
              </span>
              <span class="mt-1 block text-xs text-muted-foreground">{{ nextRun(task) }}</span>
            </button>
            <Button
              v-if="task.last_session_id"
              variant="link"
              size="sm"
              class="col-start-1 row-start-2 justify-self-start px-0 sm:col-start-2 sm:row-start-1"
              as-child
            >
              <RouterLink :to="`/c/${task.last_session_id}`">查看对话</RouterLink>
            </Button>
            <Switch
              class="col-start-2 row-start-1 sm:col-start-3"
              :aria-label="`启用定时任务：${task.name}`"
              :model-value="task.enabled"
              :disabled="saving"
              @update:model-value="toggleTask(task, $event === true)"
            />
            <Button
              class="col-start-3 row-start-1 sm:col-start-4"
              variant="ghost"
              size="icon-sm"
              :aria-label="`删除定时任务：${task.name}`"
              title="删除"
              :disabled="saving"
              @click="askDelete($event, task)"
            >
              <Trash2Icon />
            </Button>
          </article>
        </div>
        <div v-else class="flex flex-col items-center gap-3 rounded-xl border border-dashed px-4 py-16">
          <CalendarClockIcon class="size-7 text-muted-foreground" />
          <p class="font-medium">暂无定时任务</p>
          <Button variant="outline" size="sm" @click="tab = 'templates'">查看任务模板</Button>
        </div>
      </TabsContent>
      <TabsContent value="templates" class="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <button
          v-for="item in templates"
          :key="item.name"
          type="button"
          class="flex min-h-28 flex-col gap-2 rounded-xl border bg-card p-4 text-left text-card-foreground transition-colors outline-none hover:bg-muted/50 focus-visible:ring-3 focus-visible:ring-ring/50"
          :disabled="saving"
          @click="openEditor($event, item)"
        >
          <span class="flex items-center gap-2 font-medium">
            <component :is="item.icon" class="size-4 shrink-0" />
            {{ item.name }}
          </span>
          <span class="line-clamp-2 text-sm leading-5 text-muted-foreground">{{ item.prompt }}</span>
        </button>
      </TabsContent>
    </Tabs>
  </ManagementPage>

  <Dialog :open="dialogOpen" @update:open="dialogOpen = saving || $event">
    <DialogContent class="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-xl" :show-close-button="!saving" @close-auto-focus="returnFocus">
      <DialogHeader class="pr-8">
        <DialogTitle>{{ editingId ? '编辑定时任务' : '新建定时任务' }}</DialogTitle>
        <DialogDescription class="sr-only">填写任务内容并设置运行时间。</DialogDescription>
      </DialogHeader>
      <form class="flex min-w-0 flex-col gap-5 dark:scheme-dark" @submit.prevent="save">
        <div class="grid gap-2">
          <Label for="schedule-name">任务名称</Label>
          <Input id="schedule-name" v-model="draft.name" placeholder="输入任务名称" maxlength="80" required />
        </div>
        <div class="grid gap-2">
          <Label for="schedule-prompt">提示词</Label>
          <Textarea id="schedule-prompt" v-model="draft.prompt" placeholder="添加提示词" maxlength="8000" class="min-h-24 max-h-48" required />
        </div>
        <div class="grid grid-cols-2 gap-3">
          <div class="grid min-w-0 gap-2">
            <Label for="schedule-effort">思考强度</Label>
            <Select v-model="draft.effort">
              <SelectTrigger id="schedule-effort" class="w-full"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem v-for="item in efforts" :key="item.id" :value="item.id">{{ item.label }}</SelectItem>
              </SelectContent>
            </Select>
          </div>
          <div class="grid min-w-0 gap-2">
            <Label for="schedule-repeat">重复方式</Label>
            <Select v-model="draft.repeat">
              <SelectTrigger id="schedule-repeat" class="w-full"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem v-for="item in repeats" :key="item.id" :value="item.id">{{ item.label }}</SelectItem>
              </SelectContent>
            </Select>
          </div>
        </div>

        <fieldset v-if="draft.repeat === 'weekly' || draft.repeat === 'biweekly'" class="min-w-0">
          <legend class="mb-2 font-medium">运行日</legend>
          <div class="grid grid-cols-7 gap-1">
            <Button
              v-for="(label, index) in weekdays"
              :key="label"
              type="button"
              :variant="draft.weekdays.includes(index) ? 'default' : 'outline'"
              class="px-0"
              :aria-label="`周${label}`"
              :aria-pressed="draft.weekdays.includes(index)"
              @click="toggleWeekday(index)"
            >
              {{ label }}
            </Button>
          </div>
        </fieldset>
        <div class="grid gap-3 sm:auto-cols-fr sm:grid-flow-col">
          <div v-if="draft.repeat === 'interval'" class="grid gap-2">
            <Label for="schedule-interval">运行间隔</Label>
            <Select v-model="draft.interval_minutes">
              <SelectTrigger id="schedule-interval" class="w-full"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem
                  v-if="draft.interval_minutes % 60 || draft.interval_minutes > 1440"
                  :value="draft.interval_minutes"
                >
                  {{ intervalText(draft.interval_minutes) }}
                </SelectItem>
                <SelectItem v-for="hour in 24" :key="hour" :value="hour * 60">{{ hour }} 小时</SelectItem>
              </SelectContent>
            </Select>
          </div>
          <div v-if="draft.repeat === 'once'" class="grid min-w-0 gap-2">
            <Label for="schedule-date">运行日期</Label>
            <Input
              id="schedule-date"
              :model-value="draft.once_on ?? ''"
              type="date"
              required
              @update:model-value="draft.once_on = String($event)"
            />
          </div>
          <div v-if="draft.repeat === 'yearly'" class="grid gap-2">
            <Label for="schedule-month">月份</Label>
            <Select v-model="draft.month">
              <SelectTrigger id="schedule-month" class="w-full"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem v-for="month in 12" :key="month" :value="month">{{ month }} 月</SelectItem>
              </SelectContent>
            </Select>
          </div>
          <div v-if="draft.repeat === 'yearly' || draft.repeat === 'monthly'" class="grid gap-2">
            <Label for="schedule-day">日期</Label>
            <Select v-model="draft.month_day">
              <SelectTrigger id="schedule-day" class="w-full"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem v-for="day in 31" :key="day" :value="day">{{ day }} 日</SelectItem>
              </SelectContent>
            </Select>
          </div>
          <div v-if="draft.repeat !== 'interval'" class="grid min-w-0 gap-2">
            <Label for="schedule-time">运行时间</Label>
            <Input id="schedule-time" v-model="time" type="time" step="1" required />
          </div>
        </div>

        <fieldset v-if="draft.repeat !== 'once'" class="flex min-w-0 flex-col gap-2">
          <div class="flex items-center justify-between gap-2">
            <span class="font-medium">有效期</span>
            <Button
              v-if="draft.valid_from || draft.valid_until"
              type="button"
              size="xs"
              variant="ghost"
              @click="draft.valid_from = null; draft.valid_until = null"
            >
              清除日期
            </Button>
            <span v-else class="text-xs text-muted-foreground">长期有效</span>
          </div>
          <div class="grid gap-3 sm:grid-cols-2">
            <div class="grid min-w-0 gap-2">
              <Label for="schedule-start" class="text-muted-foreground">开始日期</Label>
              <Input
                id="schedule-start"
                :model-value="draft.valid_from ?? ''"
                type="date"
                :max="draft.valid_until || undefined"
                @update:model-value="draft.valid_from = String($event) || null"
              />
            </div>
            <div class="grid min-w-0 gap-2">
              <Label for="schedule-end" class="text-muted-foreground">结束日期</Label>
              <Input
                id="schedule-end"
                :model-value="draft.valid_until ?? ''"
                type="date"
                :min="draft.valid_from || undefined"
                @update:model-value="draft.valid_until = String($event) || null"
              />
            </div>
          </div>
        </fieldset>
        <div class="flex justify-end gap-2">
          <Button type="button" variant="outline" :disabled="saving" @click="dialogOpen = false">取消</Button>
          <Button type="submit" :disabled="saving">{{ saving ? '保存中…' : '保存' }}</Button>
        </div>
      </form>
    </DialogContent>
  </Dialog>

  <Dialog :open="!!deleting" @update:open="!$event && !saving && (deleting = null)">
    <DialogContent :show-close-button="!saving" @close-auto-focus="returnFocus">
      <DialogHeader class="pr-8">
        <DialogTitle>删除定时任务？</DialogTitle>
        <DialogDescription class="break-all">删除「{{ deleting?.name }}」后无法恢复。</DialogDescription>
      </DialogHeader>
      <div class="flex justify-end gap-2">
        <Button variant="outline" :disabled="saving" @click="deleting = null">取消</Button>
        <Button variant="destructive" :disabled="saving" @click="removeTask">删除</Button>
      </div>
    </DialogContent>
  </Dialog>
</template>
