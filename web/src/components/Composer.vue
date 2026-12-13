<script setup lang="ts">
import {
  ArrowUpIcon, BlocksIcon, CheckIcon, ChevronDownIcon, HandIcon, PaperclipIcon, PlusIcon,
  SearchIcon, SettingsIcon, ShieldCheckIcon, SquareIcon, TriangleAlertIcon, UploadIcon, XIcon,
} from '@lucide/vue'
import { computed, nextTick, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { toast } from 'vue-sonner'
import ContextMeter from '@/components/ContextMeter.vue'
import FileName from '@/components/FileName.vue'
import {
  Attachment, AttachmentAction, AttachmentActions, AttachmentContent, AttachmentMedia, AttachmentTitle,
} from '@/components/ui/attachment'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuRadioGroup,
  DropdownMenuRadioItem, DropdownMenuSeparator, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import {
  InputGroup, InputGroupAddon, InputGroupButton, InputGroupInput, InputGroupTextarea,
} from '@/components/ui/input-group'
import { Popover, PopoverAnchor, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { useDraftPreviews } from '@/composables/useDraftPreviews'
import { useOpenSettings } from '@/composables/useSettings'
import { composerState, type CatalogSkill, type DraftFile } from '@/lib/composerState'
import { composerShortcut, composing, keys } from '@/lib/shortcuts'
import { cn } from '@/lib/utils'

const props = withDefaults(
  defineProps<{
    busy?: boolean
    configPending?: boolean
    disabled?: boolean
    hero?: boolean
    placeholder?: string
    model?: string
    models?: { id: string; label: string }[]
    effort?: string
    permission?: 'ask' | 'assist' | 'full'
    allowImages?: boolean
    skills?: CatalogSkill[]
    context?: {
      limit: number
      system: number
      tools: number
      messages: number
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
    skills: () => [],
    context: () => ({ limit: 131_072, system: 0, tools: 0, messages: 0, skills: 0 }),
  },
)
const emit = defineEmits<{
  submit: [text: string, files: File[], skills: string[]]
  stop: []
  'update:model': [model: string]
  'update:effort': [effort: string]
  'update:permission': [mode: 'ask' | 'assist' | 'full']
}>()

const MAX_FILES = 4
const MAX_BYTES = 8 * 1024 * 1024

const router = useRouter()
const openSettings = useOpenSettings()
const pending = defineModel<DraftFile[]>('files', { required: true })
const selectedSkills = defineModel<CatalogSkill[]>('selectedSkills', { required: true })
const previews = useDraftPreviews(pending)
const fileInput = ref<HTMLInputElement>()
const dragging = ref(false)
const attachOpen = ref(false)
const skillQuery = ref('')
let restoreInput = false
const form = ref<HTMLFormElement>()
const slashList = ref<HTMLElement>()
const text = defineModel<string>({ default: '' })
const slashIndex = ref(0)
const slashOpen = ref(false)
const draftState = computed(() => composerState(text.value, pending.value.length, selectedSkills.value.length))
const canSend = computed(() => !props.disabled && draftState.value.canSend)

const efforts = [
  { id: 'off', label: '关闭' },
  { id: 'low', label: '低' },
  { id: 'medium', label: '中' },
  { id: 'high', label: '高' },
  { id: 'max', label: '极高' },
]

const permissions = [
  {
    id: 'ask',
    label: '请求批准',
    shortLabel: '询问',
    detail: '编辑外部文件和使用互联网时始终询问',
    icon: HandIcon,
  },
  {
    id: 'assist',
    label: '帮我批准',
    shortLabel: '自动',
    detail: '仅对检测到的风险操作请求批准',
    icon: ShieldCheckIcon,
  },
  {
    id: 'full',
    label: '完全访问权限',
    shortLabel: '全权',
    detail: '可不受限制地访问互联网和项目外的文件',
    icon: TriangleAlertIcon,
  },
] as const
const currentPermission = computed(() => permissions.find((item) => item.id === props.permission) ?? permissions[1])

const contextParts = computed(() => {
  const base = props.context
  const selected = selectedSkills.value.reduce(
    (sum, skill) => sum + Math.ceil(`${skill.title}\n${skill.description}`.length / 2),
    0,
  )
  return [
    { key: 'system', label: '系统提示词', tokens: base.system, color: 'bg-foreground/80' },
    { key: 'tools', label: '工具（含 MCP）', tokens: base.tools, color: 'bg-foreground/55' },
    { key: 'messages', label: '对话消息', tokens: base.messages, color: 'bg-foreground/35' },
    { key: 'skills', label: '技能', tokens: base.skills + selected, color: 'bg-foreground' },
  ]
})

const modelLabel = computed(
  () => modelOptions.value.find((item) => item.id === props.model)?.label || props.model || '选择模型',
)
const shortModelLabel = computed(() => modelLabel.value.replace(/^DeepSeek (?=V\d)/, ''))
const effortLabel = computed(() => efforts.find((item) => item.id === props.effort)?.label ?? '高')

const modelOptions = computed(() => {
  const options = props.models.map((item) => ({ id: item.id, label: item.label }))
  if (props.model && !options.some((item) => item.id === props.model)) {
    options.unshift({ id: props.model, label: props.model })
  }
  return options
})

const slashQuery = computed(() => text.value.startsWith(keys.skills) && !/\s/.test(text.value) ? text.value.slice(1) : null)
const slashMatches = computed(() => matchSkills(slashQuery.value ?? ''))
const attachSkills = computed(() => matchSkills(skillQuery.value))

function matchSkills(query: string) {
  const needle = query.trim().toLowerCase()
  if (!needle) return props.skills
  return props.skills.filter((skill) =>
    [skill.name, skill.title, skill.description].some((item) => item.toLowerCase().includes(needle)),
  )
}

function hasSkill(name: string) {
  return selectedSkills.value.some((skill) => skill.name === name)
}

function removeSkill(name: string) {
  selectedSkills.value = selectedSkills.value.filter((skill) => skill.name !== name)
}

function chooseSkill(skill: CatalogSkill, fromSlash = false) {
  if (!hasSkill(skill.name)) selectedSkills.value = [...selectedSkills.value, skill]
  if (fromSlash) {
    text.value = ''
    nextTick(focus)
    return
  }
  restoreInput = true
  attachOpen.value = false
}

function closeAttachmentPicker(event: Event) {
  if (!restoreInput) return
  restoreInput = false
  event.preventDefault()
  nextTick(focus)
}

function openSkillLibrary(importZip = false) {
  attachOpen.value = false
  router.push(importZip ? { path: '/skills', query: { import: '1' } } : '/skills')
}

function pickFiles() {
  restoreInput = true
  attachOpen.value = false
  fileInput.value?.click()
}

watch(attachOpen, (open) => {
  if (!open) skillQuery.value = ''
})

function addFiles(list: File[]) {
  if (props.disabled) return
  const next = [...pending.value]
  for (const file of list) {
    if (next.length >= MAX_FILES) {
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
    next.push({ key: crypto.randomUUID(), file })
  }
  pending.value = next
}

function removeFile(key: string) {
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
  if (!canSend.value) return
  if (slashOpen.value) {
    const selected = slashMatches.value[slashIndex.value]
    if (selected) chooseSkill(selected, true)
    return
  }
  const typed = text.value.trim()
  if (!props.busy && !props.allowImages && pending.value.some(item => item.file.type.startsWith('image/'))) {
    toast.error('当前模型不支持图片，请更换模型或移除图片后再发送')
    return
  }
  const skills = selectedSkills.value.map((skill) => skill.name)
  const files = pending.value.map((item) => item.file)
  pending.value = []
  selectedSkills.value = []
  attachOpen.value = false
  emit('submit', typed, files, skills)
  text.value = ''
}

watch(slashQuery, (query) => {
  slashIndex.value = 0
  slashOpen.value = query !== null
})

function onKeydown(event: KeyboardEvent) {
  const action = composerShortcut(event, slashOpen.value)
  if (!action) return
  event.preventDefault()
  if (action === 'close') {
    slashOpen.value = false
    return
  }
  if (action === 'choose' || action === 'send') {
    if (!event.repeat) submit()
    return
  }
  const count = slashMatches.value.length
  if (count) {
    const step = action === 'next' ? 1 : -1
    slashIndex.value = (slashIndex.value + step + count) % count
    const row = slashList.value?.children[slashIndex.value]
    row?.scrollIntoView({ block: 'nearest' })
  }
}

function focus() {
  form.value?.querySelector('textarea')?.focus()
}

defineExpose({ focus, draftState })
</script>

<template>
  <Popover v-model:open="slashOpen">
    <PopoverAnchor as-child>
      <form
        ref="form"
        aria-label="消息输入区"
        class="@container min-w-0"
        @submit.prevent="submit"
        @dragover.prevent="dragging = !disabled"
        @dragleave="dragging = false"
        @drop="onDrop"
      >
        <InputGroup class="composer-box" :data-dragging="dragging || undefined">
          <InputGroupAddon
            v-if="draftState.hasContext"
            align="block-start"
            class="max-h-36 flex-wrap gap-1.5 overflow-y-auto px-3 pt-3 pb-0"
          >
            <Attachment v-for="item in pending" :key="item.key" size="sm" class="max-w-56 flex-nowrap">
              <AttachmentMedia :variant="previews.has(item.key) ? 'image' : 'icon'">
                <img v-if="previews.has(item.key)" :src="previews.get(item.key)" :alt="item.file.name" />
                <PaperclipIcon v-else />
              </AttachmentMedia>
              <AttachmentContent>
                <AttachmentTitle><FileName :name="item.file.name" /></AttachmentTitle>
              </AttachmentContent>
              <AttachmentActions>
                <AttachmentAction type="button" :aria-label="'移除附件 ' + item.file.name" @click="removeFile(item.key)">
                  <XIcon />
                </AttachmentAction>
              </AttachmentActions>
            </Attachment>
            <Badge v-for="skill in selectedSkills" :key="skill.name" variant="secondary" class="h-7 max-w-full pr-1">
              <BlocksIcon />
              <span class="min-w-0 truncate">{{ skill.title }}</span>
              <Button
                type="button"
                size="icon-xs"
                variant="ghost"
                :aria-label="'移除技能 ' + skill.title"
                @click="removeSkill(skill.name)"
              >
                <XIcon />
              </Button>
            </Badge>
          </InputGroupAddon>

          <InputGroupTextarea
            v-model="text"
            :placeholder="placeholder"
            :disabled="disabled"
            aria-label="消息"
            :aria-controls="slashOpen ? 'composer-slash-list' : undefined"
            :aria-activedescendant="slashOpen && slashMatches.length ? 'composer-slash-' + slashIndex : undefined"
            rows="1"
            :class="cn(
              'max-h-[140px] px-[18px] pt-[15px] pb-[9px] text-[15px] leading-[1.55] md:text-[15px] @max-[426px]:px-4 @max-[426px]:text-base',
              hero ? 'min-h-[83px]' : 'min-h-[61px]',
            )"
            @focus="slashOpen = slashQuery !== null"
            @keydown="onKeydown"
            @paste="onPaste"
          />

          <InputGroupAddon
            align="block-end"
            class="gap-[3px] px-2.5 pt-0 pb-[9px] text-(--workspace-muted) @max-[426px]:gap-0 @max-[426px]:px-2 @max-[280px]:flex-wrap"
          >
            <Popover v-model:open="attachOpen">
              <PopoverTrigger as-child>
                <InputGroupButton
                  size="icon-sm"
                  class="rounded-full text-foreground"
                  aria-label="添加附件或技能"
                  title="添加附件或技能"
                  :disabled="disabled || busy"
                >
                  <PlusIcon class="size-5" />
                </InputGroupButton>
              </PopoverTrigger>
              <PopoverContent
                side="top"
                align="start"
                :collision-padding="12"
                aria-label="添加附件或技能"
                class="max-h-(--reka-popover-content-available-height) w-80 gap-1 overflow-y-auto p-1"
                @close-auto-focus="closeAttachmentPicker"
              >
                <Button variant="ghost" type="button" class="justify-start" @click="pickFiles">
                  <PaperclipIcon />添加文件
                </Button>
                <div class="border-t px-1 pt-2">
                  <InputGroup>
                    <InputGroupInput v-model="skillQuery" type="search" placeholder="搜索技能" aria-label="搜索技能" />
                    <InputGroupAddon><SearchIcon /></InputGroupAddon>
                  </InputGroup>
                </div>
                <div class="min-h-20 max-h-56 overflow-y-auto" role="group" aria-label="可用技能">
                  <p v-if="!attachSkills.length" class="py-4 text-center text-sm text-muted-foreground">没有匹配的技能</p>
                  <Button
                    v-for="skill in attachSkills"
                    :key="skill.name"
                    variant="ghost"
                    type="button"
                    class="h-auto w-full justify-start gap-2 py-2 text-left"
                    :aria-pressed="hasSkill(skill.name)"
                    @click="chooseSkill(skill)"
                  >
                    <BlocksIcon class="text-muted-foreground" />
                    <span class="min-w-0 flex-1">
                      <span class="block truncate">{{ skill.title }}</span>
                      <span class="block truncate text-xs font-normal text-muted-foreground">{{ skill.description }}</span>
                    </span>
                    <CheckIcon v-if="hasSkill(skill.name)" />
                  </Button>
                </div>
                <div class="flex flex-col border-t pt-1">
                  <Button variant="ghost" type="button" class="justify-start" @click="openSkillLibrary(true)">
                    <UploadIcon />从本地添加技能
                  </Button>
                  <Button variant="ghost" type="button" class="justify-start" @click="openSkillLibrary()">
                    <SettingsIcon />管理技能
                  </Button>
                </div>
              </PopoverContent>
            </Popover>

            <DropdownMenu>
              <DropdownMenuTrigger as-child>
                <InputGroupButton
                  size="sm"
                  :class="cn(
                    'h-8 gap-1 rounded-lg px-1.5 text-[12.5px] font-normal @max-[426px]:px-1',
                    permission === 'full' && 'text-destructive hover:text-destructive',
                  )"
                  :disabled="disabled"
                  :aria-label="currentPermission.label"
                  :title="currentPermission.label"
                >
                  <component :is="currentPermission.icon" class="size-[15px]" />
                  <span class="@max-[426px]:hidden">{{ currentPermission.label }}</span>
                  <span class="text-xs @min-[426px]:hidden">{{ currentPermission.shortLabel }}</span>
                  <ChevronDownIcon class="size-[13px] @max-[426px]:hidden" />
                </InputGroupButton>
              </DropdownMenuTrigger>
              <DropdownMenuContent side="top" align="start" :collision-padding="12" class="w-72 max-w-[calc(100vw-1.5rem)]">
                <DropdownMenuLabel>工具权限</DropdownMenuLabel>
                <DropdownMenuRadioGroup :model-value="permission">
                  <DropdownMenuRadioItem
                    v-for="item in permissions"
                    :key="item.id"
                    :value="item.id"
                    @select="emit('update:permission', item.id)"
                  >
                    <component :is="item.icon" :class="item.id === 'full' && 'text-destructive'" />
                    <span>
                      <span class="block">{{ item.label }}</span>
                      <span class="block text-xs leading-5 text-muted-foreground">{{ item.detail }}</span>
                    </span>
                  </DropdownMenuRadioItem>
                </DropdownMenuRadioGroup>
              </DropdownMenuContent>
            </DropdownMenu>
            <ContextMeter :limit="context.limit" :parts="contextParts" />

            <DropdownMenu>
              <DropdownMenuTrigger as-child>
                <InputGroupButton
                  size="sm"
                  class="ml-auto h-8 min-w-0 shrink rounded-lg px-1 text-[12.5px] text-foreground @max-[426px]:text-xs"
                  data-settings-trigger="model"
                  :disabled="disabled || configPending"
                  :aria-label="'选择模型，当前 ' + modelLabel"
                  :title="modelLabel"
                >
                  <span class="truncate @max-[426px]:hidden">{{ modelLabel }}</span>
                  <span class="truncate @min-[426px]:hidden">{{ shortModelLabel }}</span>
                </InputGroupButton>
              </DropdownMenuTrigger>
              <DropdownMenuContent side="top" align="end" :collision-padding="12" class="w-64 max-w-[calc(100vw-1.5rem)]">
                <DropdownMenuLabel>模型</DropdownMenuLabel>
                <DropdownMenuRadioGroup :model-value="model" @update:model-value="emit('update:model', String($event))">
                  <DropdownMenuRadioItem v-for="item in modelOptions" :key="item.id" :value="item.id">
                    <span class="min-w-0 break-all">{{ item.label }}</span>
                  </DropdownMenuRadioItem>
                </DropdownMenuRadioGroup>
                <DropdownMenuSeparator />
                <DropdownMenuItem @select="openSettings('model')">
                  <SettingsIcon />管理供应商
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
            <DropdownMenu>
              <DropdownMenuTrigger as-child>
                <InputGroupButton
                  size="sm"
                  class="mr-1 h-8 gap-1 rounded-lg px-1 text-[12.5px] font-normal @max-[426px]:text-xs"
                  :disabled="disabled || configPending"
                  :aria-label="'思考强度，当前 ' + effortLabel"
                  title="思考强度"
                >
                  {{ effortLabel }}<ChevronDownIcon class="size-[13px] @max-[346px]:hidden" />
                </InputGroupButton>
              </DropdownMenuTrigger>
              <DropdownMenuContent side="top" align="end" :collision-padding="12" class="w-36">
                <DropdownMenuLabel>思考强度</DropdownMenuLabel>
                <DropdownMenuRadioGroup :model-value="effort" @update:model-value="emit('update:effort', String($event))">
                  <DropdownMenuRadioItem v-for="item in efforts" :key="item.id" :value="item.id">
                    {{ item.label }}
                  </DropdownMenuRadioItem>
                </DropdownMenuRadioGroup>
              </DropdownMenuContent>
            </DropdownMenu>

            <InputGroupButton
              v-if="busy"
              size="icon-sm"
              class="size-[34px] rounded-full"
              :variant="canSend ? 'outline' : 'default'"
              aria-label="停止回复"
              title="停止回复"
              @click="emit('stop')"
            >
              <SquareIcon class="size-[13px] fill-current" />
            </InputGroupButton>
            <InputGroupButton
              v-if="!busy || canSend"
              size="icon-sm"
              type="submit"
              variant="default"
              class="size-[34px] rounded-full disabled:bg-muted disabled:text-muted-foreground disabled:opacity-100"
              :disabled="!canSend"
              :aria-label="busy ? '追加消息' : '发送消息'"
              :title="busy ? '追加消息（Enter）' : '发送（Enter）'"
            >
              <ArrowUpIcon class="size-[19px]" />
            </InputGroupButton>
          </InputGroupAddon>
        </InputGroup>
        <input ref="fileInput" type="file" multiple hidden @change="onPick" />
      </form>
    </PopoverAnchor>
    <PopoverContent
      side="top"
      align="start"
      :collision-padding="12"
      class="max-h-(--reka-popover-content-available-height) w-(--reka-popover-trigger-width) gap-1 overflow-hidden p-1"
      aria-label="选择技能"
      @escape-key-down="event => { if (composing(event)) event.preventDefault() }"
      @open-auto-focus.prevent
      @close-auto-focus.prevent
    >
      <p class="px-2 py-1 text-xs text-muted-foreground">技能（{{ slashMatches.length }}）</p>
      <p v-if="!slashMatches.length" class="px-2 py-3 text-sm text-muted-foreground">没有匹配的技能</p>
      <div id="composer-slash-list" ref="slashList" class="relative max-h-60 overflow-y-auto" role="listbox" aria-label="技能建议">
        <Button
          v-for="(skill, index) in slashMatches"
          :id="'composer-slash-' + index"
          :key="skill.name"
          type="button"
          role="option"
          :aria-selected="index === slashIndex"
          :variant="index === slashIndex ? 'secondary' : 'ghost'"
          class="w-full justify-start gap-2"
          @mouseenter="slashIndex = index"
          @mousedown.prevent
          @click="chooseSkill(skill, true)"
        >
          <BlocksIcon />
          <span class="max-w-1/2 truncate">{{ skill.title }}</span>
          <span class="min-w-0 truncate font-normal text-muted-foreground">{{ skill.description }}</span>
        </Button>
      </div>
    </PopoverContent>
  </Popover>
</template>

<style scoped>
.composer-box {
  background: var(--workspace-input);
  border-color: var(--workspace-edge);
  border-radius: var(--workspace-composer-radius);
  box-shadow: var(--workspace-shadow);
  transition: border-color 180ms, box-shadow 180ms;
}

.composer-box:focus-within {
  border-color: color-mix(in srgb, var(--workspace-edge) 78%, var(--workspace-muted));
  box-shadow: var(--workspace-shadow-focus);
}

.composer-box[data-dragging] {
  outline: 2px solid var(--ring);
}

@media (prefers-reduced-motion: reduce) {
  .composer-box {
    transition: none;
  }
}
</style>
