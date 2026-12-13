<script setup lang="ts">
import {
  BlocksIcon,
  CheckIcon,
  ChevronRightIcon,
  FileIcon,
  FileInputIcon,
  FileOutputIcon,
  FileTextIcon,
  type LucideIcon,
  PlusIcon,
  PresentationIcon,
  RefreshCwIcon,
  SearchIcon,
  UploadIcon,
} from '@lucide/vue'
import { DialogTrigger } from 'reka-ui'
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { toast } from 'vue-sonner'
import MarkdownText from '@/components/MarkdownText.vue'
import ManagementPage from '@/components/ManagementPage.vue'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { Switch } from '@/components/ui/switch'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { api, ApiError } from '@/lib/api'
import type { SkillInfo } from '@/lib/types'

type Tab = 'market' | 'builtin' | 'installed'

const skillIcons: Record<string, LucideIcon> = {
  docx: FileTextIcon,
  pdf: FileIcon,
  pptx: PresentationIcon,
  'read-uploads': FileInputIcon,
  'write-output': FileOutputIcon,
}

const route = useRoute()
const skills = ref<SkillInfo[]>([])
const tab = ref<Tab>('builtin')
const query = ref('')
const selected = ref<SkillInfo | null>(null)
const skillBody = ref<string | null>(null)
const toolbar = ref<HTMLElement>()
let detailTrigger: HTMLElement | null = null
const loading = ref(true)
const adding = ref(false)
const importing = ref(false)
const installAfterImport = ref(true)
const draggingZip = ref(false)
const zipInput = ref<HTMLInputElement>()
const busyName = ref('')

const installedCount = computed(
  () => skills.value.filter((skill) => skill.source === 'user' || (skill.source === 'market' && skill.installed)).length,
)

const visible = computed(() => {
  const q = query.value.trim().toLowerCase()
  return skills.value.filter((skill) => {
    if (tab.value === 'market' && skill.source !== 'market') return false
    if (tab.value === 'builtin' && skill.source !== 'builtin') return false
    if (tab.value === 'installed' && !(skill.source === 'user' || (skill.source === 'market' && skill.installed))) {
      return false
    }
    if (!q) return true
    return [skill.title, skill.name, skill.description].some((text) => text.toLowerCase().includes(q))
  })
})

async function load() {
  loading.value = true
  try {
    skills.value = (await api.listSkills()).skills
    if (selected.value && !skills.value.some((skill) => skill.name === selected.value?.name)) {
      selected.value = null
    }
  } catch (error) {
    toast.error(error instanceof ApiError ? error.message : '技能加载失败')
  } finally {
    loading.value = false
  }
}

function openSkill(skill: SkillInfo, event?: MouseEvent) {
  detailTrigger = event?.currentTarget instanceof HTMLElement ? event.currentTarget : null
  selected.value = skill
}

function restoreFocus() {
  const target = detailTrigger?.isConnected ? detailTrigger : toolbar.value?.querySelector('input')
  target?.focus()
  detailTrigger = null
}

watch(selected, async (skill, _, onCleanup) => {
  if (!skill) return
  skillBody.value = null
  let current = true
  onCleanup(() => {
    current = false
  })
  try {
    const detail = await api.getSkill(skill.name)
    if (current) skillBody.value = detail.body
  } catch (error) {
    if (!current) return
    selected.value = null
    toast.error(error instanceof ApiError ? error.message : '技能内容加载失败')
  }
})

async function install(skill: SkillInfo) {
  busyName.value = skill.name
  try {
    await api.installSkill(skill.name)
    skill.installed = true
    await load()
  } catch (error) {
    toast.error(error instanceof ApiError ? error.message : '安装失败')
  } finally {
    busyName.value = ''
  }
}

async function removeUserSkill(skill: SkillInfo) {
  busyName.value = skill.name
  try {
    await api.removeSkill(skill.name)
    if (selected.value?.name === skill.name) selected.value = null
    await load()
  } catch (error) {
    toast.error(error instanceof ApiError ? error.message : '移除失败')
  } finally {
    busyName.value = ''
  }
}

function openZipPicker() {
  zipInput.value?.click()
}

async function importZip(file: File) {
  if (importing.value) return
  if (!file.name.toLowerCase().endsWith('.zip')) {
    toast.error('请上传 .zip 压缩包')
    return
  }
  importing.value = true
  try {
    const bytes = new Uint8Array(await file.arrayBuffer())
    let binary = ''
    const step = 0x8000
    for (let i = 0; i < bytes.length; i += step) {
      binary += String.fromCharCode(...bytes.subarray(i, i + step))
    }
    const result = await api.importSkill(file.name, btoa(binary), installAfterImport.value)
    toast.success(`已导入 ${result.title}`)
    const showImported = adding.value
    adding.value = false
    await load()
    if (showImported && !selected.value) {
      tab.value = 'installed'
      query.value = ''
      const imported = skills.value.find(skill => skill.name === result.name && skill.source === 'user')
      openSkill(imported ?? { ...result, description: '', source: 'user' })
    }
  } catch (error) {
    toast.error(error instanceof ApiError ? error.message : '导入失败')
  } finally {
    importing.value = false
    if (zipInput.value) zipInput.value.value = ''
  }
}

function onZipPick(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (file) void importZip(file)
}

function onZipDrop(event: DragEvent) {
  draggingZip.value = false
  const file = event.dataTransfer?.files?.[0]
  if (file) void importZip(file)
}

watch(
  () => route.query.import,
  (value) => {
    if (value === '1') adding.value = true
  },
  { immediate: true },
)

onMounted(load)
</script>

<template>
  <ManagementPage title="技能">
    <template #actions>
      <Dialog v-model:open="adding">
        <DialogTrigger as-child>
          <Button :disabled="importing">
            <PlusIcon />
            导入技能
          </Button>
        </DialogTrigger>
        <DialogContent class="max-h-[90dvh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>导入技能</DialogTitle>
            <DialogDescription>
              上传包含 SKILL.md 的 ZIP 压缩包，文件头需用 YAML 声明技能名称和描述。
            </DialogDescription>
          </DialogHeader>
          <input ref="zipInput" type="file" accept=".zip,application/zip" hidden @change="onZipPick" />
          <Button
            type="button"
            variant="outline"
            class="h-auto flex-col gap-3 rounded-xl border-dashed px-4 py-10"
            :class="{ 'bg-muted': draggingZip }"
            :disabled="importing"
            @click="openZipPicker"
            @dragover.prevent="draggingZip = true"
            @dragleave="draggingZip = false"
            @drop.prevent="onZipDrop"
          >
            <UploadIcon class="size-7 text-muted-foreground" />
            {{ importing ? '正在导入…' : '拖入 ZIP 文件或点击上传' }}
          </Button>
          <label class="flex items-center justify-between gap-3">
            导入后立即启用
            <Switch v-model="installAfterImport" :disabled="importing" />
          </label>
        </DialogContent>
      </Dialog>
    </template>

    <Tabs v-model="tab" class="min-w-0 gap-6">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <TabsList aria-label="技能来源">
          <TabsTrigger value="market">市场</TabsTrigger>
          <TabsTrigger value="builtin">内置</TabsTrigger>
          <TabsTrigger value="installed">已安装 {{ installedCount }}</TabsTrigger>
        </TabsList>
        <div ref="toolbar" class="flex w-full min-w-0 items-center gap-2 sm:w-auto">
          <div class="relative min-w-0 flex-1 sm:w-56">
            <SearchIcon class="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input v-model="query" type="search" placeholder="搜索技能" aria-label="搜索技能" class="pl-9" />
          </div>
          <Button variant="outline" size="icon" title="刷新" aria-label="刷新技能" :disabled="loading" @click="load">
            <RefreshCwIcon :class="loading && 'animate-spin'" />
          </Button>
        </div>
      </div>
      <TabsContent :key="tab" :value="tab">
        <p v-if="loading" role="status" class="py-12 text-center text-muted-foreground">正在加载技能…</p>
        <div v-else-if="!visible.length" class="flex flex-col items-center gap-3 rounded-xl border border-dashed px-4 py-12 text-center text-muted-foreground">
          <template v-if="query.trim()">
            <p>没有匹配的技能</p>
            <Button variant="outline" size="sm" @click="query = ''">清除搜索</Button>
          </template>
          <template v-else-if="tab !== 'builtin'">
            <p>{{ tab === 'market' ? '市场还没有可安装的技能。' : '还没有安装额外技能。内置技能可以直接在对话里使用。' }}</p>
            <Button variant="outline" size="sm" @click="tab = 'builtin'">查看内置技能</Button>
          </template>
          <p v-else>还没有内置技能。</p>
        </div>
        <ul v-else class="divide-y overflow-hidden rounded-xl border">
          <li v-for="skill in visible" :key="skill.source + ':' + skill.name" class="flex items-center hover:bg-muted/50">
            <button
              type="button"
              class="flex min-w-0 flex-1 items-center gap-3 p-4 text-left focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset focus-visible:outline-none sm:gap-3.5 sm:px-5 sm:py-4.5"
              aria-haspopup="dialog"
              @click="openSkill(skill, $event)"
            >
              <span class="flex size-9 shrink-0 items-center justify-center rounded-lg bg-muted">
                <component :is="skillIcons[skill.name] ?? BlocksIcon" class="size-4.5" />
              </span>
              <span class="flex min-w-0 flex-1 flex-col gap-1">
                <span class="flex min-w-0 flex-wrap items-baseline gap-x-2">
                  <span class="font-medium wrap-anywhere">{{ skill.title }}</span>
                  <span v-if="skill.title !== skill.name" class="font-mono text-xs text-muted-foreground wrap-anywhere">{{ skill.name }}</span>
                </span>
                <span class="line-clamp-2 leading-5 text-muted-foreground wrap-anywhere">{{ skill.description }}</span>
              </span>
              <span v-if="skill.source === 'market' && skill.installed" class="flex shrink-0 items-center gap-1 text-xs text-muted-foreground">
                <CheckIcon class="size-4" />
                <span class="sr-only sm:not-sr-only">已安装</span>
              </span>
              <ChevronRightIcon class="size-4 shrink-0 text-muted-foreground" />
            </button>
            <Button
              v-if="skill.source === 'market' && !skill.installed"
              variant="outline"
              size="sm"
              class="mr-4"
              :disabled="!!busyName"
              @click="install(skill)"
            >
              使用
            </Button>
          </li>
        </ul>
      </TabsContent>
    </Tabs>

    <Sheet :open="!!selected" @update:open="(open) => { if (!open) selected = null }">
      <SheetContent
        side="right"
        class="gap-0 data-[side=right]:w-full data-[side=right]:sm:max-w-lg"
        @close-auto-focus.prevent="restoreFocus"
      >
        <template v-if="selected">
          <SheetHeader class="border-b px-5 py-4 pr-14">
            <SheetTitle class="text-base wrap-anywhere">{{ selected.title }}</SheetTitle>
            <SheetDescription class="font-mono text-xs wrap-anywhere">{{ selected.name }}</SheetDescription>
          </SheetHeader>
          <div class="min-h-0 flex-1 overflow-y-auto p-5">
            <p class="mb-4 leading-relaxed text-muted-foreground wrap-anywhere">{{ selected.description }}</p>
            <p v-if="skillBody === null" role="status" class="text-muted-foreground">正在加载技能内容…</p>
            <MarkdownText v-else :source="skillBody" class="leading-7 wrap-anywhere" />
          </div>
          <div v-if="selected.source === 'user' || (selected.source === 'market' && !selected.installed)" class="flex justify-end border-t p-4">
            <Button v-if="selected.source === 'user'" variant="destructive" :disabled="!!busyName" @click="removeUserSkill(selected)">
              移除
            </Button>
            <Button v-else :disabled="!!busyName" @click="install(selected)">使用</Button>
          </div>
        </template>
      </SheetContent>
    </Sheet>
  </ManagementPage>
</template>
