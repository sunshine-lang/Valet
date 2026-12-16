<script setup lang="ts">
import {
  ActivityIcon, ChevronDownIcon, Maximize2Icon, Minimize2Icon, PanelRightCloseIcon,
  PanelsTopLeftIcon, PlusIcon, XIcon,
} from '@lucide/vue'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import NewTabPage from '@/components/NewTabPage.vue'
import RunPanel from '@/components/RunPanel.vue'
import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import {
  activeTab, clampPanelWidth, type WorkspaceTab,
} from '@/lib/workspaceTabs'
import { useChatStore } from '@/stores/chat'
import { useWorkspaceTabsStore } from '@/stores/workspaceTabs'

const props = defineProps<{ sessionKey: string }>()
const emit = defineEmits<{ collapse: [] }>()

const tabs = useWorkspaceTabsStore()
const chat = useChatStore()
const panel = computed(() => tabs.panelFor(props.sessionKey))
const current = computed(() => activeTab(panel.value))
const root = ref<HTMLElement | null>(null)
const strip = ref<HTMLElement | null>(null)
const overflow = ref(false)
const overflowOpen = ref(false)
const renderedWidth = ref(0)
const tabIcons = { new: PanelsTopLeftIcon, run: ActivityIcon }
let stripObserver: ResizeObserver | null = null
let rootObserver: ResizeObserver | null = null
let dragging = false
let startX = 0
let startWidth = 0

function runFor(tab: WorkspaceTab) {
  return tab.runId ? chat.runsById[tab.runId] : undefined
}

function measureOverflow() {
  overflow.value = !!strip.value && strip.value.scrollWidth > strip.value.clientWidth + 1
}

function chooseFromList(id: string) {
  tabs.activate(props.sessionKey, id)
  overflowOpen.value = false
}

function onTabScroll(top: number) {
  const tab = current.value
  if (tab) tabs.setScroll(props.sessionKey, tab.id, top)
}

// 拖动分隔条调整右栏宽度；双击恢复默认比例。
function availableWidth() {
  return root.value?.parentElement?.clientWidth ?? window.innerWidth
}

function move(e: PointerEvent, startX: number, startWidth: number) {
  const next = startWidth + (startX - e.clientX)
  tabs.setWidth(props.sessionKey, clampPanelWidth(next, availableWidth()))
}

function resizeBy(delta: number) {
  const width = root.value?.getBoundingClientRect().width ?? renderedWidth.value
  if (!width) return
  tabs.setWidth(props.sessionKey, clampPanelWidth(width + delta, availableWidth()))
}

function stopDrag() {
  dragging = false
  window.removeEventListener('pointermove', onPointerMove)
  window.removeEventListener('pointerup', stopDrag)
  window.removeEventListener('pointercancel', stopDrag)
  document.body.style.removeProperty('cursor')
  document.body.style.removeProperty('user-select')
}

function onPointerMove(e: PointerEvent) {
  if (dragging) move(e, startX, startWidth)
}

function startDrag(e: PointerEvent) {
  if (e.button !== 0) return
  e.preventDefault()
  startX = e.clientX
  startWidth = root.value?.getBoundingClientRect().width ?? renderedWidth.value
  dragging = true
  document.body.style.cursor = 'col-resize'
  document.body.style.userSelect = 'none'
  window.addEventListener('pointermove', onPointerMove)
  window.addEventListener('pointerup', stopDrag)
  window.addEventListener('pointercancel', stopDrag)
}

function resetWidth() {
  tabs.setWidth(props.sessionKey, null)
}

function onSeparatorKey(e: KeyboardEvent) {
  if (e.key === 'ArrowLeft') {
    e.preventDefault()
    resizeBy(16)
  } else if (e.key === 'ArrowRight') {
    e.preventDefault()
    resizeBy(-16)
  } else if (e.key === 'Enter') {
    e.preventDefault()
    resetWidth()
  }
}

onMounted(() => {
  measureOverflow()
  stripObserver = new ResizeObserver(measureOverflow)
  if (strip.value) stripObserver.observe(strip.value)
  rootObserver = new ResizeObserver(() => {
    renderedWidth.value = Math.round(root.value?.getBoundingClientRect().width ?? 0)
  })
  if (root.value) rootObserver.observe(root.value)
  renderedWidth.value = Math.round(root.value?.getBoundingClientRect().width ?? 0)
})
onBeforeUnmount(() => {
  stripObserver?.disconnect()
  rootObserver?.disconnect()
  if (dragging) stopDrag()
})
function ensureActiveVisible() {
  const container = strip.value
  const item = container?.querySelector<HTMLElement>('.tab-item.active')
  if (!container || !item) return
  const left = item.offsetLeft
  const right = left + item.offsetWidth
  if (left < container.scrollLeft) container.scrollLeft = left
  else if (right > container.scrollLeft + container.clientWidth) container.scrollLeft = right - container.clientWidth
}

watch(() => [panel.value.tabs.length, panel.value.activeId, panel.value.width, panel.value.expanded], async () => {
  await nextTick()
  measureOverflow()
  ensureActiveVisible()
})
</script>

<template>
  <aside
    ref="root"
    id="workspace-panel"
    class="workspace-panel flex min-h-0 min-w-0 flex-col bg-background"
    aria-label="右侧栏"
    :data-session="sessionKey"
    :data-expanded="panel.expanded || undefined"
  >
    <header class="flex h-(--workspace-header-height) shrink-0 items-center gap-0.5 border-b pr-1.5 pl-1">
      <div
        ref="strip"
        class="tab-strip flex min-w-0 flex-1 items-center gap-1 overflow-x-auto"
        role="tablist"
        aria-label="右侧标签"
      >
        <div
          v-for="tab in panel.tabs" :key="tab.id"
          class="tab-item"
          :class="{ active: tab.id === panel.activeId }"
          role="presentation"
        >
          <button
            type="button"
            role="tab"
            class="tab-select"
            :aria-selected="tab.id === panel.activeId"
            :aria-controls="'tab-content-' + tab.id"
            :title="tab.title"
            @click="tabs.activate(sessionKey, tab.id)"
          >
            <component :is="tabIcons[tab.kind]" class="size-3.5 shrink-0" />
            <span class="truncate">{{ tab.title }}</span>
          </button>
          <button
            type="button"
            class="tab-close"
            :aria-label="'关闭 ' + tab.title"
            :title="'关闭 ' + tab.title"
            @click.stop="tabs.close(sessionKey, tab.id)"
          >
            <XIcon class="size-3.5" />
          </button>
        </div>
      </div>

      <Button
        variant="ghost" size="icon-sm" class="text-muted-foreground"
        aria-label="新建标签" title="新建标签" @click="tabs.addNew(sessionKey)"
      >
        <PlusIcon />
      </Button>

      <Popover v-if="overflow" v-model:open="overflowOpen">
        <PopoverTrigger as-child>
          <Button variant="ghost" size="icon-sm" class="text-muted-foreground" aria-label="全部标签" title="全部标签">
            <ChevronDownIcon />
          </Button>
        </PopoverTrigger>
        <PopoverContent align="end" class="w-60 p-1.5" aria-label="全部标签">
          <p class="px-2 pt-1 pb-1.5 text-xs text-muted-foreground">全部标签</p>
          <div class="max-h-64 space-y-0.5 overflow-y-auto">
            <div
              v-for="tab in panel.tabs" :key="tab.id"
              class="flex items-center gap-1 rounded-md pr-1"
              :class="tab.id === panel.activeId ? 'bg-accent' : 'hover:bg-accent/60'"
            >
              <button
                type="button"
                class="min-w-0 flex-1 truncate rounded px-2 py-1.5 text-left text-[13px]"
                :aria-current="tab.id === panel.activeId ? 'true' : undefined"
                @click="chooseFromList(tab.id)"
              >
                {{ tab.title }}
              </button>
              <button
                type="button"
                class="rounded p-1.5 text-muted-foreground hover:text-foreground"
                :aria-label="'关闭 ' + tab.title"
                @click="tabs.close(sessionKey, tab.id)"
              >
                <XIcon class="size-3.5" />
              </button>
            </div>
          </div>
        </PopoverContent>
      </Popover>

      <Button
        variant="ghost" size="icon-sm" class="text-muted-foreground"
        :aria-label="panel.expanded ? '还原侧栏' : '放大侧栏'"
        :title="panel.expanded ? '还原侧栏' : '放大侧栏'"
        @click="tabs.toggleExpanded(sessionKey)"
      >
        <Minimize2Icon v-if="panel.expanded" /><Maximize2Icon v-else />
      </Button>
      <Button
        variant="ghost" size="icon-sm" class="text-muted-foreground"
        aria-label="收起右侧栏" title="收起右侧栏" @click="emit('collapse')"
      >
        <PanelRightCloseIcon />
      </Button>
    </header>

    <div :id="'tab-content-' + (current?.id ?? 'empty')" class="flex min-h-0 flex-1 flex-col" role="tabpanel">
      <NewTabPage
        v-if="current?.kind === 'new'"
        :key="current.id"
        :tab="current"
        @input="tabs.setInput(sessionKey, current.id, $event)"
        @scroll="onTabScroll"
      />
      <RunPanel
        v-else-if="current?.kind === 'run' && runFor(current)"
        :key="current.id"
        embedded
        :run="runFor(current)!"
        :number="current.round ?? 0"
        :scroll-top="current.scrollTop"
        @scroll="onTabScroll"
      />
      <div v-else-if="current" role="status" class="flex min-h-0 flex-1 items-center justify-center p-6 text-sm text-muted-foreground">
        本轮运行数据暂时不可用
      </div>
      <div v-else role="status" class="flex min-h-0 flex-1 items-center justify-center p-6 text-sm text-muted-foreground">
        没有打开的标签
      </div>
    </div>

    <div
      class="panel-resizer"
      role="separator"
      aria-orientation="vertical"
      aria-label="调整右侧栏宽度"
      :aria-valuenow="renderedWidth"
      tabindex="0"
      title="拖动调整右侧栏宽度，双击恢复默认"
      @pointerdown="startDrag"
      @dblclick="resetWidth"
      @keydown="onSeparatorKey"
    />
  </aside>
</template>

<style scoped>
.workspace-panel {
  position: relative;
  container: panel / inline-size;
}
.tab-strip {
  position: relative;
  scrollbar-width: none;
}
.tab-strip::-webkit-scrollbar {
  display: none;
}
.tab-item {
  display: flex;
  flex: 0 0 auto;
  max-width: 168px;
  min-width: 0;
  align-items: center;
  border-radius: 8px;
  color: var(--muted-foreground);
  transition: background-color 140ms, color 140ms;
}
.tab-item:hover {
  background: var(--accent);
}
.tab-item.active {
  background: var(--muted);
  color: var(--foreground);
}
.tab-select {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 6px;
  padding: 6px 3px 6px 9px;
  font-size: 12.5px;
  outline: none;
}
.tab-close {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  padding: 6px 6px 6px 3px;
  border-radius: 6px;
  color: var(--muted-foreground);
}
.tab-close:hover {
  color: var(--foreground);
}
.tab-select:focus-visible,
.tab-close:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: -1px;
  border-radius: 6px;
}
.panel-resizer {
  position: absolute;
  inset-block: 0;
  left: -4px;
  width: 7px;
  cursor: col-resize;
  touch-action: none;
  outline: none;
}
.panel-resizer::after {
  content: "";
  position: absolute;
  inset-block: 0;
  left: 3px;
  width: 1px;
  background: transparent;
  transition: background-color 140ms;
}
.panel-resizer:hover::after,
.panel-resizer:focus-visible::after {
  background: color-mix(in oklab, var(--ring) 55%, transparent);
}
@media (width < 680px) {
  .panel-resizer {
    display: none;
  }
}
</style>
