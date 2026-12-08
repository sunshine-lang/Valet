<script setup lang="ts">
import { ArrowUpIcon, CheckIcon, ChevronRightIcon, FileTextIcon, FolderIcon, HammerIcon, HandIcon, PaperclipIcon, PinIcon, PlusIcon, SettingsIcon, ShieldCheckIcon, SparklesIcon, SquareIcon, TriangleAlertIcon, UploadIcon, XIcon } from '@lucide/vue'
import { computed, nextTick, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { toast } from 'vue-sonner'
import ContextMeter from '@/components/ContextMeter.vue'
import {
  Attachment,
  AttachmentAction,
  AttachmentActions,
  AttachmentContent,
  AttachmentGroup,
  AttachmentMedia,
  AttachmentTitle,
} from '@/components/ui/attachment'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Command,
  CommandEmpty,
  CommandInput,
  CommandItem,
  CommandList,
} from '@/components/ui/command'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Popover, PopoverAnchor, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Textarea } from '@/components/ui/textarea'
import { directMode } from '@/lib/agui'
import { api } from '@/lib/api'
import { applyMention, mentionQuery as mentionToken } from '@/lib/mentions'
import type { MentionFile, WorkspaceFile, WorkspaceListing } from '@/lib/types'
import { cn } from '@/lib/utils'

interface CatalogSkill {
  name: string
  title: string
  description: string
}

const props = withDefaults(
  defineProps<{
    busy?: boolean
    disabled?: boolean
    hero?: boolean
    placeholder?: string
    model?: string
    models?: { id: string; label: string }[]
    effort?: string
    permission?: 'ask' | 'assist' | 'full'
    allowImages?: boolean
    previewText?: string
    threadId?: string
    workspacePath?: string
    workspace?: WorkspaceFile[]
    skills?: CatalogSkill[]
    context?: {
      limit: number
      system: number
      tools: number
      messages: number
      connectors: number
      skills: number
    }
  }>(),
  {
    busy: false,
    disabled: false,
    hero: false,
    placeholder: '发消息…',
    model: '',
    models: () => [],
    effort: 'high',
    permission: 'assist',
    allowImages: false,
    previewText: '',
    threadId: '',
    workspacePath: '',
    workspace: () => [],
    skills: () => [],
    context: () => ({ limit: 131_072, system: 0, tools: 0, messages: 0, connectors: 0, skills: 0 }),
  },
)
const emit = defineEmits<{
  submit: [text: string, files: File[], skills: string[], mentions: string[]]
  stop: []
  'update:model': [model: string]
  'update:effort': [effort: string]
  'update:permission': [mode: 'ask' | 'assist' | 'full']
  'update:workspace': [path: string]
}>()

const MAX_FILES = 4
const MAX_BYTES = 8 * 1024 * 1024

interface PendingFile {
  key: string
  file: File
  preview?: string
}

const router = useRouter()
const pending = ref<PendingFile[]>([])
const selectedSkills = ref<CatalogSkill[]>([])
const selectedMentions = ref<MentionFile[]>([])
const mentionFiles = ref<MentionFile[]>([])
const mentionLoading = ref(false)
const mentionIndex = ref(0)
let mentionRequest = 0
let mentionTimer: ReturnType<typeof setTimeout> | undefined
const fileInput = ref<HTMLInputElement>()
const dragging = ref(false)
const attachOpen = ref(false)
const attachPage = ref<'files' | 'skills'>('files')

const skillTints = [
  'bg-sky-100 text-sky-700',
  'bg-emerald-100 text-emerald-700',
  'bg-violet-100 text-violet-700',
  'bg-amber-100 text-amber-800',
  'bg-rose-100 text-rose-700',
]

function skillTint(name: string) {
  let total = 0
  for (const char of name) total += char.charCodeAt(0)
  return skillTints[total % skillTints.length]
}

function skillInitial(skill: CatalogSkill) {
  return (skill.title.trim() || skill.name).slice(0, 1).toUpperCase()
}

const efforts = [
  { id: 'off', label: '关闭' },
  { id: 'low', label: '低' },
  { id: 'medium', label: '中' },
  { id: 'high', label: '高' },
  { id: 'max', label: '极高' },
]

const permissionOpen = ref(false)
const permissions = [
  {
    id: 'ask' as const,
    label: '请求批准',
    detail: '写文件、改文件和删除前询问你',
    icon: HandIcon,
  },
  {
    id: 'assist' as const,
    label: '帮我批准',
    detail: '写文件、改文件和删除前询问你',
    icon: ShieldCheckIcon,
  },
  {
    id: 'full' as const,
    label: '完全访问权限',
    detail: '工具直接执行，不再询问',
    icon: TriangleAlertIcon,
  },
]
const folderOpen = ref(false)
const folderListing = ref<WorkspaceListing | null>(null)
const folderLoading = ref(false)
const knownFolderName = ref('')
const folderLabel = computed(() => knownFolderName.value || props.workspacePath.split('/').filter(Boolean).at(-1) || '工作区')

watch(
  () => props.workspacePath,
  async (path) => {
    if (!directMode) return
    try {
      const listing = await api.directories(path)
      if (path === props.workspacePath) knownFolderName.value = listing.name
    } catch {
      knownFolderName.value = ''
    }
  },
  { immediate: true },
)
const permissionLabel = computed(() => permissions.find((item) => item.id === props.permission)?.label ?? '帮我批准')
const permissionIcon = computed(() => permissions.find((item) => item.id === props.permission)?.icon ?? ShieldCheckIcon)

const menuOpen = ref(false)
const contextOpen = ref(false)

const contextParts = computed(() => {
  const base = props.context
  const selected = selectedSkills.value.reduce(
    (sum, skill) => sum + Math.ceil(`${skill.title}\n${skill.description}`.length / 2),
    0,
  )
  return [
    { key: 'system', label: '系统提示词', tokens: base.system, dot: 'bg-blue-500', bar: 'bg-blue-500' },
    { key: 'tools', label: '工具及子智能体', tokens: base.tools, dot: 'bg-emerald-500', bar: 'bg-emerald-500' },
    { key: 'messages', label: '对话消息', tokens: base.messages, dot: 'bg-orange-400', bar: 'bg-orange-400' },
    { key: 'connectors', label: '连接器及MCP', tokens: base.connectors, dot: 'bg-violet-500', bar: 'bg-violet-500' },
    { key: 'skills', label: '技能', tokens: base.skills + selected, dot: 'bg-pink-500', bar: 'bg-pink-500' },
  ]
})

const modelLabel = computed(
  () => modelOptions.value.find((item) => item.id === props.model)?.label || props.model || '选择模型',
)
const effortLabel = computed(() => efforts.find((item) => item.id === props.effort)?.label ?? '高')

async function showFolder(path: string) {
  folderLoading.value = true
  try {
    folderListing.value = await api.directories(path)
  } catch {
    folderListing.value = null
    toast.error('打不开这个目录')
  } finally {
    folderLoading.value = false
  }
}

async function onFolderOpen(value: boolean) {
  folderOpen.value = value
  if (!value) {
    restoreComposerFocus()
    return
  }
  permissionOpen.value = false
  closeAttach()
  menuOpen.value = false
  contextOpen.value = false
  await showFolder(props.workspacePath)
}

function useFolder(path: string) {
  emit('update:workspace', path)
  folderOpen.value = false
}

function onMenuOpen(value: boolean) {
  menuOpen.value = value
  if (!value) return
  closeAttach()
  contextOpen.value = false
  permissionOpen.value = false
  folderOpen.value = false
}

function closeAttach() {
  attachOpen.value = false
  attachPage.value = 'files'
}

function onAttachOpen(value: boolean) {
  if (value) {
    attachOpen.value = true
    menuOpen.value = false
    contextOpen.value = false
    permissionOpen.value = false
    folderOpen.value = false
    return
  }
  closeAttach()
  restoreComposerFocus()
}

function onPermissionOpen(value: boolean) {
  permissionOpen.value = value
  if (!value) return
  closeAttach()
  menuOpen.value = false
  folderOpen.value = false
  contextOpen.value = false
}

function chooseSkill(skill: CatalogSkill) {
  if (!selectedSkills.value.some((item) => item.name === skill.name)) {
    selectedSkills.value = [...selectedSkills.value, skill]
  }
  closeAttach()
  nextTick(resize)
}

function openSkillLibrary(importZip = false) {
  closeAttach()
  router.push(importZip ? { path: '/skills', query: { import: '1' } } : '/skills')
}

function pickFiles() {
  closeAttach()
  fileInput.value?.click()
}

function toggleSkill(skill: CatalogSkill) {
  const exists = selectedSkills.value.some((item) => item.name === skill.name)
  selectedSkills.value = exists
    ? selectedSkills.value.filter((item) => item.name !== skill.name)
    : [...selectedSkills.value, skill]
}

function chooseModel(id: string) {
  emit('update:model', id)
}

function chooseEffort(id: string) {
  emit('update:effort', id)
}

const modelOptions = computed(() => {
  const options = props.models.map((item) => ({ id: item.id, label: item.label }))
  if (props.model && !options.some((item) => item.id === props.model)) {
    options.unshift({ id: props.model, label: props.model })
  }
  return options
})

const text = defineModel<string>({ default: '' })
const textarea = ref<HTMLTextAreaElement>()
function bindTextarea(el: unknown) {
  const node = el && typeof el === 'object' && '$el' in el ? (el as { $el?: unknown }).$el : el
  textarea.value = node instanceof HTMLTextAreaElement ? node : undefined
}
const cursor = ref(0)
const slashIndex = ref(0)

function syncCursor() {
  cursor.value = textarea.value?.selectionStart ?? text.value.length
}

function onInput() {
  syncCursor()
  resize()
}

const activeMention = computed(() => mentionToken(text.value, cursor.value))

const slashQuery = computed(() => {
  const match = text.value.match(/^\/(\S*)$/)
  return match ? match[1] : null
})

const paletteOpen = computed(() => activeMention.value !== null || slashQuery.value !== null)
const paletteDismissed = ref(false)
watch([activeMention, slashQuery], () => {
  paletteDismissed.value = false
})
const showPalette = computed(() => paletteOpen.value && !paletteDismissed.value)

function restoreComposerFocus() {
  setTimeout(() => {
    textarea.value?.focus()
  }, 0)
}

function onPaletteOpen(open: boolean) {
  if (open) return
  paletteDismissed.value = true
  restoreComposerFocus()
}

function onPaletteEscape(event: Event) {
  event.preventDefault()
  if (slashQuery.value !== null) {
    text.value = ''
    restoreComposerFocus()
    return
  }
  if (activeMention.value !== null) {
    const next = applyMention(text.value, cursor.value)
    text.value = next.text
    nextTick(() => {
      textarea.value?.setSelectionRange(next.cursor, next.cursor)
      syncCursor()
      resize()
      textarea.value?.focus()
    })
  }
}

const slashMatches = computed(() => {
  const query = slashQuery.value
  if (query === null) return []
  const needle = query.toLowerCase()
  return props.skills.filter((skill) =>
    [skill.name, skill.title, skill.description].some((item) => item.toLowerCase().includes(needle)),
  )
})

function chooseMention(file: MentionFile) {
  if (!selectedMentions.value.some((item) => item.path === file.path)) {
    if (selectedMentions.value.length >= 8) {
      toast.error('一次最多点名 8 个文件')
      return
    }
    selectedMentions.value = [...selectedMentions.value, file]
  }
  const next = applyMention(text.value, cursor.value)
  text.value = next.text
  nextTick(() => {
    textarea.value?.setSelectionRange(next.cursor, next.cursor)
    syncCursor()
    resize()
    textarea.value?.focus()
  })
}

function removeMention(path: string) {
  selectedMentions.value = selectedMentions.value.filter((item) => item.path !== path)
}

async function loadMentions(query: string) {
  const request = ++mentionRequest
  mentionLoading.value = true
  try {
    const response = await api.workspaceFiles(query, props.threadId, props.workspacePath)
    if (request === mentionRequest) mentionFiles.value = response.files
  } catch {
    if (request === mentionRequest) mentionFiles.value = []
  } finally {
    if (request === mentionRequest) mentionLoading.value = false
  }
}

watch(activeMention, (query) => {
  mentionIndex.value = 0
  clearTimeout(mentionTimer)
  if (query === null) {
    mentionFiles.value = []
    mentionLoading.value = false
    return
  }
  if (!directMode) {
    const needle = query.toLowerCase()
    mentionFiles.value = props.workspace
      .filter((file) => file.kind === 'file' && (!needle || file.path.toLowerCase().includes(needle)))
      .slice(0, 30)
      .map((file) => ({ path: file.path, name: file.name, kind: 'project' as const }))
    return
  }
  mentionLoading.value = true
  mentionTimer = setTimeout(() => {
    void loadMentions(query)
  }, 120)
})

watch(mentionFiles, (files) => {
  if (mentionIndex.value >= files.length) mentionIndex.value = 0
})

function activateSkill(skill: CatalogSkill) {
  if (!selectedSkills.value.some((item) => item.name === skill.name)) {
    selectedSkills.value = [...selectedSkills.value, skill]
  }
  text.value = ''
  slashIndex.value = 0
  nextTick(resize)
}

function addFiles(list: File[]) {
  for (const file of list) {
    if (pending.value.length >= MAX_FILES) {
      toast.error(`一次最多 ${MAX_FILES} 个文件`)
      break
    }
    if (file.size > MAX_BYTES) {
      toast.error(`${file.name} 超过 8 MB`)
      continue
    }
    if (file.type.startsWith('image/') && !props.allowImages) {
      toast.error('当前模型不支持图片')
      continue
    }
    pending.value.push({
      key: crypto.randomUUID(),
      file,
      preview: file.type.startsWith('image/') ? URL.createObjectURL(file) : undefined,
    })
  }
}

function removeFile(key: string) {
  const item = pending.value.find((file) => file.key === key)
  if (item?.preview) URL.revokeObjectURL(item.preview)
  pending.value = pending.value.filter((file) => file.key !== key)
}

function onPick(event: Event) {
  const input = event.target as HTMLInputElement
  addFiles([...(input.files ?? [])])
  input.value = ''
}

function onPaste(event: ClipboardEvent) {
  const files = [...(event.clipboardData?.files ?? [])]
  if (!files.length) return
  event.preventDefault()
  addFiles(files)
}

function onDrop(event: DragEvent) {
  dragging.value = false
  const files = [...(event.dataTransfer?.files ?? [])]
  if (!files.length) return
  event.preventDefault()
  addFiles(files)
}

function submit() {
  const typed = text.value.trim()
  const skills = selectedSkills.value.map((skill) => skill.name)
  const mentions = selectedMentions.value.map((item) => item.path)
  if ((!typed && !pending.value.length && !skills.length && !mentions.length) || props.disabled) return
  const files = pending.value.map((item) => item.file)
  for (const item of pending.value) if (item.preview) URL.revokeObjectURL(item.preview)
  pending.value = []
  selectedSkills.value = []
  selectedMentions.value = []
  closeAttach()
  emit('submit', typed, files, skills, mentions)
  text.value = ''
  nextTick(resize)
}

watch(slashQuery, () => {
  slashIndex.value = 0
})

function onKeydown(e: KeyboardEvent) {
  if (activeMention.value !== null) {
    if (mentionFiles.value.length && e.key === 'ArrowDown') {
      e.preventDefault()
      mentionIndex.value = (mentionIndex.value + 1) % mentionFiles.value.length
      return
    }
    if (mentionFiles.value.length && e.key === 'ArrowUp') {
      e.preventDefault()
      mentionIndex.value = (mentionIndex.value - 1 + mentionFiles.value.length) % mentionFiles.value.length
      return
    }
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault()
      const file = mentionFiles.value[mentionIndex.value]
      if (file) chooseMention(file)
      else if (!mentionLoading.value) submit()
      return
    }
    if (e.key === 'Escape') {
      e.preventDefault()
      const next = applyMention(text.value, cursor.value)
      text.value = next.text
      nextTick(() => {
        textarea.value?.setSelectionRange(next.cursor, next.cursor)
        syncCursor()
        resize()
      })
      return
    }
  }
  if (slashQuery.value !== null) {
    if (slashMatches.value.length && e.key === 'ArrowDown') {
      e.preventDefault()
      slashIndex.value = (slashIndex.value + 1) % slashMatches.value.length
      return
    }
    if (slashMatches.value.length && e.key === 'ArrowUp') {
      e.preventDefault()
      slashIndex.value = (slashIndex.value - 1 + slashMatches.value.length) % slashMatches.value.length
      return
    }
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault()
      const skill = slashMatches.value[slashIndex.value]
      if (skill) activateSkill(skill)
      return
    }
    if (e.key === 'Escape') {
      e.preventDefault()
      text.value = ''
      return
    }
  }
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
    e.preventDefault()
    submit()
  }
}

const ghostText = computed(() => (!text.value && props.previewText ? props.previewText : ''))

function resize() {
  const el = textarea.value
  if (!el) return
  const measure = ghostText.value
  if (measure) {
    const previous = el.value
    el.value = measure
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 240)}px`
    el.value = previous
    return
  }
  el.style.height = 'auto'
  el.style.height = `${Math.min(el.scrollHeight, 240)}px`
}

watch(ghostText, () => nextTick(resize))

function focus() {
  textarea.value?.focus()
}

defineExpose({ focus })
</script>

<template>
  <Popover :open="showPalette" :modal="false" @update:open="onPaletteOpen">
    <PopoverAnchor as-child>
      <div
        :class="cn(
          'relative rounded-2xl border bg-background shadow-[0_2px_12px_-4px_rgba(0,0,0,0.08)] transition-shadow focus-within:shadow-[0_4px_20px_-6px_rgba(0,0,0,0.14)] focus-within:ring-1 focus-within:ring-ring/40',
          hero ? 'p-4' : 'p-3',
          dragging && 'ring-1 ring-foreground/30',
        )"
        @dragover.prevent="dragging = true"
        @dragleave="dragging = false"
        @drop="onDrop"
      >
        <AttachmentGroup v-if="pending.length" class="mb-2">
          <Attachment v-for="item in pending" :key="item.key" size="xs">
            <AttachmentMedia v-if="item.preview" variant="image">
              <img :src="item.preview" alt="" />
            </AttachmentMedia>
            <AttachmentContent>
              <AttachmentTitle>{{ item.file.name }}</AttachmentTitle>
            </AttachmentContent>
            <AttachmentActions>
              <AttachmentAction :aria-label="`移除 ${item.file.name}`" @click="removeFile(item.key)">
                <XIcon />
              </AttachmentAction>
            </AttachmentActions>
          </Attachment>
        </AttachmentGroup>
        <div class="flex flex-wrap items-start gap-2">
          <Badge
            v-for="skill in selectedSkills"
            :key="skill.name"
            variant="secondary"
            class="mt-0.5 max-w-full bg-sky-100 text-[13px] text-sky-900 dark:bg-sky-950/70 dark:text-sky-100"
          >
            <HammerIcon class="text-sky-500" />
            <span class="truncate">{{ skill.title }}</span>
            <button type="button" class="rounded-full p-0.5 hover:bg-sky-200/80 dark:hover:bg-sky-900" title="取消技能" @click="toggleSkill(skill)">
              <XIcon class="size-3" />
            </button>
          </Badge>
          <Badge
            v-for="file in selectedMentions"
            :key="file.path"
            variant="secondary"
            class="mt-0.5 max-w-full bg-sky-100 text-[13px] text-sky-900 dark:bg-sky-950/70 dark:text-sky-100"
          >
            <FileTextIcon class="text-sky-500" />
            <span class="max-w-52 truncate" :title="file.path">{{ file.path }}</span>
            <button type="button" class="rounded-full p-0.5 hover:bg-sky-200/80 dark:hover:bg-sky-900" title="取消文件" @click="removeMention(file.path)">
              <XIcon class="size-3" />
            </button>
          </Badge>
          <SparklesIcon v-if="hero && !selectedSkills.length && !selectedMentions.length" class="mt-1 size-4 shrink-0 text-violet-500/80" />
          <div class="relative min-w-0 flex-1">
            <div
              v-if="ghostText"
              class="pointer-events-none absolute inset-0 whitespace-pre-wrap text-[14px] leading-6 text-muted-foreground/45"
            >{{ ghostText }}</div>
            <Textarea
              :ref="bindTextarea"
              v-model="text"
              :placeholder="ghostText ? '' : placeholder"
              :disabled="disabled"
              rows="1"
              :class="cn(
                'w-full resize-none rounded-none border-0 bg-transparent px-0 py-0 text-[14px] leading-6 shadow-none ring-0 focus-visible:ring-0 field-sizing-fixed md:text-[14px] dark:bg-transparent',
                hero ? 'min-h-20' : 'min-h-6',
              )"
              @input="onInput"
              @keyup="syncCursor"
              @click="syncCursor"
              @select="syncCursor"
              @keydown="onKeydown"
              @paste="onPaste"
            />
          </div>
        </div>
        <div class="mt-2 flex items-center gap-1">
          <input ref="fileInput" type="file" multiple class="hidden" @change="onPick" />
          <Popover :open="attachOpen" :modal="false" @update:open="onAttachOpen">
            <PopoverTrigger as-child>
              <button
                type="button"
                :class="cn(
                  'flex size-8 items-center justify-center rounded-full border text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-50',
                  attachOpen && 'bg-muted text-foreground',
                )"
                :title="attachOpen ? '关闭' : '添加'"
                :disabled="disabled || busy"
              >
                <XIcon v-if="attachOpen" class="size-4" />
                <PlusIcon v-else class="size-4" />
              </button>
            </PopoverTrigger>
            <PopoverContent
              side="top"
              align="start"
              class="w-auto max-w-none gap-0 p-0"
              @open-auto-focus.prevent
              @close-auto-focus.prevent
            >
              <div class="flex items-end">
                <div class="w-44 overflow-hidden rounded-2xl border bg-popover py-1 text-popover-foreground shadow-lg">
                  <button
                    v-if="!directMode"
                    type="button"
                    class="flex h-11 w-full items-center gap-3 px-3 text-left text-[14px] hover:bg-muted/70"
                    @mouseenter="attachPage = 'files'"
                    @click="pickFiles"
                  >
                    <PaperclipIcon class="size-4" />
                    添加文件
                  </button>
                  <button
                    type="button"
                    :class="cn(
                      'flex h-11 w-full items-center gap-2.5 px-3 text-left text-[14px]',
                      attachPage === 'skills' ? 'bg-sky-100 text-sky-950 dark:bg-sky-950/70 dark:text-sky-100' : 'hover:bg-muted/70',
                    )"
                    @mouseenter="attachPage = 'skills'"
                    @click="attachPage = 'skills'"
                  >
                    <HammerIcon class="size-4 shrink-0 text-sky-500" />
                    <span class="min-w-0 flex-1">技能</span>
                    <ChevronRightIcon class="size-3.5 shrink-0 text-muted-foreground" />
                  </button>
                </div>
                <Command
                  v-if="attachPage === 'skills'"
                  class="mb-1 ml-2 max-h-[28rem] w-80 rounded-2xl border shadow-lg"
                >
                  <CommandInput placeholder="搜索技能" />
                  <CommandList>
                    <p v-if="!skills.length" class="px-3 py-6 text-center text-[13px] text-muted-foreground">没有匹配的技能</p>
                    <CommandEmpty>没有匹配的技能</CommandEmpty>
                    <CommandItem
                      v-for="skill in skills"
                      :key="skill.name"
                      :value="`${skill.name} ${skill.title} ${skill.description}`"
                      class="items-start"
                      @select="chooseSkill(skill)"
                    >
                      <span :class="cn('flex size-7 shrink-0 items-center justify-center rounded-lg text-[13px] font-medium', skillTint(skill.name))">
                        {{ skillInitial(skill) }}
                      </span>
                      <span class="min-w-0">
                        <span class="block truncate text-[14px] leading-5 font-medium">{{ skill.title }}</span>
                        <span class="block truncate text-[12px] leading-5 text-muted-foreground">{{ skill.description }}</span>
                      </span>
                    </CommandItem>
                  </CommandList>
                  <div class="border-t py-1">
                    <button
                      v-if="!directMode"
                      type="button"
                      class="flex h-10 w-full items-center gap-2.5 px-3 text-left text-[13px] hover:bg-muted/60"
                      @click="openSkillLibrary(true)"
                    >
                      <UploadIcon class="size-4" />
                      从本地添加技能
                    </button>
                    <button
                      type="button"
                      class="flex h-10 w-full items-center gap-2.5 px-3 text-left text-[13px] hover:bg-muted/60"
                      @click="openSkillLibrary(false)"
                    >
                      <SettingsIcon class="size-4" />
                      管理技能
                    </button>
                  </div>
                </Command>
              </div>
            </PopoverContent>
          </Popover>
          <Popover v-if="directMode" :open="folderOpen" :modal="false" @update:open="onFolderOpen">
            <PopoverTrigger as-child>
              <button
                type="button"
                class="inline-flex h-8 max-w-36 items-center gap-1.5 rounded-full px-2 text-[13px] text-muted-foreground hover:bg-muted disabled:opacity-50"
                :disabled="disabled"
                :title="folderListing?.path || workspacePath || '工作目录'"
              >
                <FolderIcon class="size-3.5 shrink-0" />
                <span class="truncate">{{ folderLabel }}</span>
              </button>
            </PopoverTrigger>
            <PopoverContent
              side="top"
              align="start"
              class="max-h-72 w-64 gap-0 overflow-y-auto p-1"
              @open-auto-focus.prevent
              @close-auto-focus.prevent
            >
              <div class="px-3 py-2 text-[12px] text-muted-foreground">
                工作目录 · {{ folderListing?.name || folderLabel }}
              </div>
              <button
                type="button"
                class="flex h-9 w-full items-center gap-2 rounded-sm px-3 text-left text-[13px] hover:bg-muted/70"
                @click="useFolder(folderListing ? folderListing.path : workspacePath)"
              >
                <CheckIcon class="size-3.5 shrink-0" />
                使用这个目录
              </button>
              <button
                v-if="folderListing?.parent !== null && folderListing"
                type="button"
                class="flex h-9 w-full items-center rounded-sm px-3 text-left text-[13px] text-muted-foreground hover:bg-muted/70"
                @click="showFolder(folderListing.parent || '')"
              >
                上一级
              </button>
              <p v-if="folderLoading" class="px-3 py-2 text-[13px] text-muted-foreground">加载中…</p>
              <p v-else-if="folderListing && !folderListing.directories.length" class="px-3 py-2 text-[13px] text-muted-foreground">没有子目录</p>
              <button
                v-for="dir in folderListing?.directories ?? []"
                :key="dir.path"
                type="button"
                class="flex h-9 w-full items-center gap-2 rounded-sm px-3 text-left text-[13px] hover:bg-muted/70"
                @click="showFolder(dir.path)"
              >
                <FolderIcon class="size-3.5 shrink-0 text-muted-foreground" />
                <span class="truncate">{{ dir.name }}</span>
                <ChevronRightIcon class="ml-auto size-3.5 shrink-0 text-muted-foreground" />
              </button>
            </PopoverContent>
          </Popover>
          <DropdownMenu :open="permissionOpen" @update:open="onPermissionOpen">
            <DropdownMenuTrigger as-child>
              <button
                type="button"
                :class="cn(
                  'inline-flex h-8 items-center gap-1.5 rounded-full px-2 text-[13px] hover:bg-muted disabled:opacity-50',
                  permission === 'full' ? 'text-orange-600' : 'text-muted-foreground',
                )"
                :disabled="disabled"
              >
                <component :is="permissionIcon" class="size-3.5" />
                {{ permissionLabel }}
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent side="top" align="start" class="w-72">
              <DropdownMenuRadioGroup
                :model-value="permission"
                @update:model-value="(value) => emit('update:permission', value as 'ask' | 'assist' | 'full')"
              >
                <DropdownMenuRadioItem
                  v-for="item in permissions"
                  :key="item.id"
                  :value="item.id"
                  class="items-start py-2.5"
                  :class="item.id === 'full' ? 'text-orange-600 focus:text-orange-600' : ''"
                >
                  <component :is="item.icon" :class="cn('mt-0.5 size-4 shrink-0', item.id === 'full' ? 'text-orange-600' : 'text-muted-foreground')" />
                  <span class="min-w-0 flex-1">
                    <span class="block text-[13px] leading-5">{{ item.label }}</span>
                    <span :class="cn('block text-[12px] leading-5', item.id === 'full' ? 'text-orange-600/80' : 'text-muted-foreground')">{{ item.detail }}</span>
                  </span>
                </DropdownMenuRadioItem>
              </DropdownMenuRadioGroup>
            </DropdownMenuContent>
          </DropdownMenu>
          <div class="ml-auto flex items-center gap-3">
            <ContextMeter v-model:open="contextOpen" :limit="context.limit" :parts="contextParts" />
            <DropdownMenu :open="menuOpen" @update:open="onMenuOpen">
              <DropdownMenuTrigger as-child>
                <button
                  type="button"
                  class="flex max-w-full items-center gap-1.5 text-[13px] text-muted-foreground hover:text-foreground disabled:opacity-50"
                  :disabled="disabled"
                >
                  <span class="truncate">{{ modelLabel }}</span>
                  <span class="shrink-0">{{ effortLabel }}</span>
                </button>
              </DropdownMenuTrigger>
              <DropdownMenuContent side="top" align="end" class="w-64">
                <DropdownMenuSub>
                  <DropdownMenuSubTrigger>
                    <span class="shrink-0">模型</span>
                    <span class="min-w-0 flex-1 truncate text-right text-muted-foreground">{{ modelLabel }}</span>
                  </DropdownMenuSubTrigger>
                  <DropdownMenuSubContent>
                    <DropdownMenuRadioGroup :model-value="model" @update:model-value="(value) => chooseModel(String(value))">
                      <DropdownMenuRadioItem v-for="item in modelOptions" :key="item.id" :value="item.id">
                        <span class="min-w-0 flex-1 truncate">{{ item.label }}</span>
                      </DropdownMenuRadioItem>
                    </DropdownMenuRadioGroup>
                  </DropdownMenuSubContent>
                </DropdownMenuSub>
                <DropdownMenuSub>
                  <DropdownMenuSubTrigger>
                    <span class="shrink-0">推理等级</span>
                    <span class="min-w-0 flex-1 truncate text-right text-muted-foreground">{{ effortLabel }}</span>
                  </DropdownMenuSubTrigger>
                  <DropdownMenuSubContent>
                    <DropdownMenuRadioGroup :model-value="effort" @update:model-value="(value) => chooseEffort(String(value))">
                      <DropdownMenuRadioItem v-for="item in efforts" :key="item.id" :value="item.id">
                        {{ item.label }}
                      </DropdownMenuRadioItem>
                    </DropdownMenuRadioGroup>
                  </DropdownMenuSubContent>
                </DropdownMenuSub>
              </DropdownMenuContent>
            </DropdownMenu>
            <Button
              v-if="busy"
              size="icon"
              class="rounded-full"
              title="停止"
              @click="emit('stop')"
            >
              <SquareIcon class="size-3.5 fill-current" />
            </Button>
            <Button
              v-else
              size="icon"
              class="rounded-full"
              :disabled="(!text.trim() && !pending.length && !selectedSkills.length) || disabled"
              title="发送（Enter）"
              @click="submit"
            >
              <ArrowUpIcon />
            </Button>
          </div>
        </div>
      </div>
    </PopoverAnchor>
    <PopoverContent
      side="top"
      align="start"
      :side-offset="8"
      class="max-h-72 w-(--reka-popover-trigger-width) gap-0 overflow-y-auto p-2"
      @open-auto-focus.prevent
      @close-auto-focus.prevent
      @escape-key-down="onPaletteEscape"
    >
      <template v-if="slashQuery !== null">
        <div class="px-2.5 pb-1 text-[12px] text-muted-foreground">技能 ({{ slashMatches.length }})</div>
        <p v-if="!slashMatches.length" class="px-2.5 py-2 text-[13px] text-muted-foreground">没有匹配的技能</p>
        <button
          v-for="(skill, index) in slashMatches"
          :key="skill.name"
          type="button"
          :class="cn(
            'flex h-8 w-full items-center gap-2 rounded-lg px-2.5 text-left text-[13px]',
            index === slashIndex ? 'bg-sky-100 text-sky-950 dark:bg-sky-950/70 dark:text-sky-100' : 'hover:bg-muted/70',
          )"
          @mouseenter="slashIndex = index"
          @click="activateSkill(skill)"
        >
          <HammerIcon class="size-4 shrink-0 text-sky-500" />
          <span class="shrink-0 font-medium">{{ skill.title }}</span>
          <span class="min-w-0 flex-1 truncate text-muted-foreground">{{ skill.description }}</span>
          <PinIcon v-if="index === slashIndex" class="size-3.5 shrink-0 text-sky-700/70 dark:text-sky-200/70" />
        </button>
      </template>
      <template v-else>
        <div class="px-2.5 pb-1 text-[12px] text-muted-foreground">文件 ({{ mentionFiles.length }})</div>
        <p v-if="mentionLoading && !mentionFiles.length" class="px-2.5 py-2 text-[13px] text-muted-foreground">查找文件…</p>
        <p v-else-if="!mentionFiles.length" class="px-2.5 py-2 text-[13px] text-muted-foreground">没有匹配的文件</p>
        <button
          v-for="(file, index) in mentionFiles"
          :key="file.path"
          type="button"
          :class="cn(
            'flex h-8 w-full items-center gap-2 rounded-lg px-2.5 text-left text-[13px]',
            index === mentionIndex ? 'bg-sky-100 text-sky-950 dark:bg-sky-950/70 dark:text-sky-100' : 'hover:bg-muted/70',
          )"
          @mouseenter="mentionIndex = index"
          @click="chooseMention(file)"
        >
          <FileTextIcon class="size-4 shrink-0 text-sky-500" />
          <span class="shrink-0 font-medium">{{ file.name }}</span>
          <span class="min-w-0 flex-1 truncate text-muted-foreground">{{ file.path }}</span>
        </button>
      </template>
    </PopoverContent>
  </Popover>
</template>
