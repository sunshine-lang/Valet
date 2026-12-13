<script setup lang="ts">
import { MessageSquareIcon, SearchIcon, XIcon } from '@lucide/vue'
import { DialogTrigger } from 'reka-ui'
import { computed, ref, watch } from 'vue'
import { Button } from '@/components/ui/button'
import {
  Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle,
} from '@/components/ui/dialog'
import { recentSessionMatches, sessionStamp } from '@/lib/recentSessions'
import { useChatStore } from '@/stores/chat'
import { useSessionsStore } from '@/stores/sessions'

const emit = defineEmits<{ select: [id: string] }>()
const sessions = useSessionsStore()
const chat = useChatStore()
const open = ref(false)
const input = ref<HTMLInputElement>()
const results = ref<HTMLUListElement>()
const query = ref('')
const matches = computed(() => recentSessionMatches(chat.recentSessions, query.value))
const selectedId = ref<string>()
const cursor = computed(() => {
  if (!selectedId.value) return 0
  return matches.value.findIndex(row => row.id === selectedId.value)
})

watch(open, () => {
  query.value = ''
  selectedId.value = undefined
})
// 后台任务完成会刷新会话顺序，仅在用户修改查询时重置选择。
watch(query, () => {
  selectedId.value = undefined
  results.value?.scrollTo(0, 0)
})

function select(id: string) {
  open.value = false
  emit('select', id)
}

function onKeydown(event: KeyboardEvent) {
  if (event.isComposing || event.keyCode === 229 || !matches.value.length) return
  if (event.key === 'Enter') {
    event.preventDefault()
    const session = matches.value[cursor.value]
    if (session) select(session.id)
  } else if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
    event.preventDefault()
    const count = matches.value.length
    const step = event.key === 'ArrowUp' ? -1 : 1
    const index = (cursor.value + step + count) % count
    selectedId.value = matches.value[index]?.id
    results.value?.children[index]?.scrollIntoView({ block: 'nearest' })
  }
}
</script>

<template>
  <Dialog v-model:open="open">
    <DialogTrigger as-child>
      <Button
        variant="ghost" size="icon-sm" aria-label="搜索对话" title="搜索对话"
        class="rounded-lg text-muted-foreground hover:bg-sidebar-accent pointer-coarse:size-11"
      >
        <SearchIcon />
      </Button>
    </DialogTrigger>
    <DialogContent class="max-h-[85dvh] grid-rows-[auto_auto_minmax(0,1fr)] gap-3 rounded-2xl p-4 sm:max-w-lg">
      <DialogHeader class="gap-1 px-1 text-left">
        <DialogTitle>搜索对话</DialogTitle>
        <DialogDescription>仅搜索已加载的最近对话标题</DialogDescription>
      </DialogHeader>
      <div class="flex items-center gap-2 rounded-xl bg-muted px-3 focus-within:ring-2 focus-within:ring-ring">
        <SearchIcon class="size-4 shrink-0 text-muted-foreground" />
        <input
          ref="input"
          v-model="query"
          role="combobox"
          aria-label="搜索最近对话标题"
          aria-controls="recent-session-results"
          :aria-expanded="!!matches.length"
          :aria-activedescendant="matches[cursor] ? 'recent-result-' + matches[cursor].id : undefined"
          aria-autocomplete="list"
          autocomplete="off"
          placeholder="输入对话标题"
          class="h-11 min-w-0 flex-1 bg-transparent text-base outline-none placeholder:text-muted-foreground sm:text-sm"
          @keydown="onKeydown"
        >
        <Button
          v-if="query" size="icon-sm" variant="ghost" aria-label="清除搜索"
          class="-mr-2" @click="query = ''; input?.focus()"
        >
          <XIcon />
        </Button>
      </div>
      <ul
        v-show="matches.length" id="recent-session-results" ref="results" role="listbox"
        aria-label="搜索结果" class="max-h-80 overflow-auto overscroll-contain"
      >
        <li
          v-for="(session, index) in matches" :id="'recent-result-' + session.id"
          :key="session.id" role="option" :aria-selected="cursor === index"
          class="flex min-h-11 cursor-pointer items-center gap-3 rounded-lg px-3 aria-selected:bg-accent"
          @pointermove="selectedId = session.id" @click="select(session.id)"
        >
          <MessageSquareIcon class="size-4 shrink-0 text-muted-foreground" />
          <span class="min-w-0 flex-1 truncate" :title="session.title">{{ session.title }}</span>
          <span v-if="chat.sessionLabel(session.id)" class="shrink-0 text-xs text-(--workspace-action)">
            {{ chat.sessionLabel(session.id) }}
          </span>
          <time v-else :datetime="session.updated_at" class="shrink-0 text-xs tabular-nums text-muted-foreground">
            {{ sessionStamp(session.updated_at) }}
          </time>
        </li>
      </ul>
      <div v-if="!matches.length" role="status" class="py-6 text-center text-muted-foreground">
        <template v-if="sessions.listFailed && !chat.recentSessions.length">
          最近对话加载失败
          <Button size="sm" variant="outline" @click="sessions.refresh()">重试</Button>
        </template>
        <template v-else>{{ chat.recentSessions.length ? '没有匹配的对话' : '还没有对话' }}</template>
      </div>
    </DialogContent>
  </Dialog>
</template>
