<script setup lang="ts">
import {
  GitCompareIcon, GlobeIcon, MessageSquareIcon, SearchIcon, TerminalIcon,
} from '@lucide/vue'
import { nextTick, onMounted, ref, watch } from 'vue'
import {
  SEARCH_UNAVAILABLE, WORKSPACE_CAPABILITIES, type CapabilityId, type WorkspaceCapability,
} from '@/lib/workspaceCapabilities'
import type { WorkspaceTab } from '@/lib/workspaceTabs'

const props = defineProps<{ tab: WorkspaceTab }>()
const emit = defineEmits<{ input: [value: string]; scroll: [top: number] }>()

const icons = {
  chat: MessageSquareIcon,
  diff: GitCompareIcon,
  terminal: TerminalIcon,
  page: GlobeIcon,
}
const notice = ref<string | null>(null)
const selected = ref<CapabilityId | null>(null)
const page = ref<HTMLElement | null>(null)
let restoring = false

function choose(capability: WorkspaceCapability) {
  selected.value = capability.id
  notice.value = capability.reason
}

function submitSearch() {
  notice.value = SEARCH_UNAVAILABLE
  selected.value = null
}

function onInput(event: Event) {
  notice.value = null
  emit('input', (event.target as HTMLInputElement).value)
}

function onScroll() {
  if (restoring) return
  emit('scroll', page.value?.scrollTop ?? 0)
}

function restoreScroll() {
  if (!page.value) return
  restoring = true
  page.value.scrollTop = props.tab.scrollTop
  nextTick(() => { restoring = false })
}

onMounted(restoreScroll)
watch(() => props.tab.scrollTop, () => {
  // 只在内容高度就绪后补一次初始位置，不覆盖用户后续滚动。
  if (!restoring && page.value && page.value.scrollHeight > page.value.clientHeight && page.value.scrollTop === 0 && props.tab.scrollTop > 0) {
    restoreScroll()
  }
})
</script>

<template>
  <div ref="page" class="new-tab min-h-0 flex-1 overflow-y-auto overscroll-contain" aria-label="新标签页" @scroll="onScroll">
    <div class="mx-auto flex min-h-full w-full max-w-[396px] flex-col justify-center px-5 py-10">
      <form role="search" class="new-tab-search" @submit.prevent="submitSearch">
        <SearchIcon class="size-4 shrink-0 text-muted-foreground" />
        <input
          :value="tab.input"
          type="text"
          class="min-w-0 flex-1 bg-transparent outline-none placeholder:text-muted-foreground"
          placeholder="搜索文件或输入 URL"
          aria-label="搜索文件或输入 URL"
          @input="onInput"
        />
      </form>

      <div class="mt-5 flex items-center justify-between px-0.5 text-xs text-muted-foreground">
        <span>打开</span>
        <span class="text-[11px]">尚未接入的能力会标明限制</span>
      </div>
      <div class="capability-grid mt-2 grid grid-cols-4 gap-2">
        <button
          v-for="capability in WORKSPACE_CAPABILITIES" :key="capability.id"
          type="button"
          class="capability-card"
          :class="{ selected: selected === capability.id }"
          :title="capability.reason"
          :aria-label="`${capability.label}，${capability.statusLabel}：${capability.reason}`"
          :aria-pressed="selected === capability.id"
          @click="choose(capability)"
          @focus="choose(capability)"
        >
          <component :is="icons[capability.id]" class="size-4 shrink-0 text-muted-foreground" />
          <span class="truncate text-[12px] font-medium">{{ capability.label }}</span>
          <span class="text-[10px] text-muted-foreground">{{ capability.statusLabel }}</span>
        </button>
      </div>
      <p role="status" aria-live="polite" class="mt-3 min-h-10 px-0.5 text-xs leading-5 text-muted-foreground wrap-anywhere">
        {{ notice ?? '终端与实时浏览器当前未接入，点击卡片可查看具体原因。' }}
      </p>
    </div>
  </div>
</template>

<style scoped>
.new-tab {
  container: newtab / inline-size;
}
.new-tab-search {
  display: flex;
  height: 40px;
  align-items: center;
  gap: 9px;
  border-radius: 16px;
  border: 1px solid var(--border);
  background: var(--card);
  padding-inline: 14px;
  font-size: 13.5px;
  box-shadow: var(--workspace-shadow);
  transition: border-color 140ms, box-shadow 140ms;
}
.new-tab-search:focus-within {
  border-color: color-mix(in oklab, var(--ring) 60%, var(--border));
  box-shadow: var(--workspace-shadow-focus);
}
.capability-card {
  display: flex;
  min-height: 64px;
  flex-direction: column;
  align-items: flex-start;
  justify-content: space-between;
  gap: 6px;
  border-radius: 10px;
  border: 1px solid var(--border);
  background: color-mix(in oklab, var(--muted) 45%, transparent);
  padding: 9px 10px;
  text-align: left;
  transition: border-color 140ms, background-color 140ms;
}
.capability-card:hover,
.capability-card.selected {
  border-color: color-mix(in oklab, var(--ring) 45%, var(--border));
  background: var(--accent);
}
.capability-card:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 1px;
}
@container newtab (max-width: 310px) {
  .capability-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
