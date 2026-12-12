<script setup lang="ts">
import {
  BlocksIcon,
  CalendarClockIcon,
  ChevronsUpDownIcon,
  CircleHelpIcon,
  LoaderCircleIcon,
  SettingsIcon,
  ShieldQuestionIcon,
  SquarePenIcon,
  Trash2Icon,
  TriangleAlertIcon,
  UserRoundIcon,
} from '@lucide/vue'
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { toast } from 'vue-sonner'
import RecentSessionSearch from '@/components/RecentSessionSearch.vue'
import { Button } from '@/components/ui/button'
import {
  Dialog, DialogClose, DialogContent, DialogDescription, DialogHeader, DialogTitle,
} from '@/components/ui/dialog'
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel,
  DropdownMenuSeparator, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import {
  Sidebar, SidebarContent, SidebarFooter, SidebarGroup, SidebarGroupContent,
  SidebarGroupLabel, SidebarHeader, SidebarMenu, SidebarMenuAction,
  SidebarMenuButton, SidebarMenuItem, SidebarTrigger, useSidebar,
} from '@/components/ui/sidebar'
import { formatCost, formatTokens } from '@/lib/format'
import { latestSessionRuns, sessionStamp } from '@/lib/recentSessions'
import type { ChatSession } from '@/lib/types'
import { useChatStore } from '@/stores/chat'
import { useSessionsStore } from '@/stores/sessions'
import { useTraceStore } from '@/stores/traces'

const route = useRoute()
const router = useRouter()
const sessions = useSessionsStore()
const chat = useChatStore()
const traces = useTraceStore()
const { isMobile, setOpenMobile } = useSidebar()
const pendingDelete = ref<ChatSession | null>(null)
let deleteTrigger: HTMLElement | null = null
const deleting = ref(false)
const places = [
  { to: '/skills', label: '技能', icon: BlocksIcon },
  { to: '/schedules', label: '定时任务', icon: CalendarClockIcon },
]

const latestRuns = computed(() => latestSessionRuns(Object.values(traces.traces).map(trace => trace.run)))
function sessionStatus(id: string) {
  if (!sessions.backendOnline) return
  if (chat.sessionId !== id) {
    const run = latestRuns.value.get(id)
    if (run?.status === 'running' && !chat.isStreaming(run.id)) return
    return run?.status
  }
  if (chat.syncFailed) return
  if (chat.pending) return 'awaiting_confirmation'
  if (chat.activeRunId) return 'running'
}

const recent = computed(() => sessions.sessions.map(session => ({
  session,
  status: sessionStatus(session.id),
  time: sessionStamp(session.updated_at),
})))

function closeMobile() {
  setOpenMobile(false)
}

function openSession(id: string) {
  closeMobile()
  void router.push({ name: 'chat', params: { id } })
}

watch(() => route.fullPath, closeMobile)
watch(isMobile, closeMobile)

function askDelete(session: ChatSession, event: MouseEvent) {
  deleteTrigger = event.currentTarget as HTMLElement
  pendingDelete.value = session
}

function restoreDeleteFocus(event: Event) {
  const target = deleteTrigger?.isConnected
    ? deleteTrigger
    : document.querySelector<HTMLElement>('[data-slot="sidebar-header"] [data-slot="sidebar-trigger"]')
  if (target) {
    event.preventDefault()
    target.focus({ preventScroll: true })
  }
  deleteTrigger = null
}

async function removeSession() {
  const session = pendingDelete.value
  if (!session || deleting.value) return
  deleting.value = true
  try {
    await sessions.remove(session.id)
    chat.forgetSession(session.id)
    pendingDelete.value = null
    if (route.name === 'chat' && route.params.id === session.id) await router.push('/')
  } catch {
    toast.error('删除失败，请重试')
  } finally {
    deleting.value = false
  }
}

function showHelp() {
  toast.message('在「设置」的「模型」页填写接口地址、API Key 和模型名称。')
}
</script>

<template>
  <Sidebar collapsible="offcanvas">
    <SidebarHeader class="h-16 shrink-0 flex-row items-center gap-0 pr-2.5 pl-5">
      <span class="min-w-0 flex-1 truncate text-[19px] font-semibold tracking-tight text-foreground">
        {{ sessions.agentName }}
      </span>
      <RecentSessionSearch @select="openSession" />
      <SidebarTrigger
        :aria-label="isMobile ? '关闭导航' : '收起侧栏'"
        :title="isMobile ? '关闭导航' : '收起侧栏'"
        class="rounded-lg text-muted-foreground hover:bg-sidebar-accent pointer-coarse:size-11"
      />
    </SidebarHeader>
    <SidebarGroup class="px-2.5 pt-0">
      <nav aria-label="主导航">
        <SidebarMenu class="gap-0">
          <SidebarMenuItem>
            <SidebarMenuButton as-child :is-active="route.name === 'home'" class="nav-link">
              <RouterLink to="/" @click="closeMobile">
                <SquarePenIcon /><span>新对话</span>
              </RouterLink>
            </SidebarMenuButton>
          </SidebarMenuItem>
          <SidebarMenuItem v-for="place in places" :key="place.to">
            <SidebarMenuButton as-child :is-active="route.path.startsWith(place.to)" class="nav-link">
              <RouterLink :to="place.to" @click="closeMobile">
                <component :is="place.icon" /><span>{{ place.label }}</span>
              </RouterLink>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </nav>
    </SidebarGroup>

    <SidebarContent>
      <SidebarGroup class="px-2.5">
        <SidebarGroupLabel class="px-2.5 text-muted-foreground">最近对话</SidebarGroupLabel>
        <SidebarGroupContent>
          <div v-if="sessions.listFailed" role="status" class="flex flex-wrap items-center gap-1 pl-2.5 text-xs text-muted-foreground">
            对话加载失败
            <Button size="xs" variant="ghost" @click="sessions.refresh()">重试</Button>
          </div>
          <SidebarMenu class="gap-0">
            <SidebarMenuItem v-for="{ session, status, time } in recent" :key="session.id">
              <SidebarMenuButton
                as-child
                :is-active="route.name === 'chat' && route.params.id === session.id"
                class="h-[35px] gap-1 rounded-lg px-2.5 pr-2.5! text-[13px] pointer-coarse:h-11 pointer-coarse:pr-11!"
              >
                <RouterLink :to="'/c/' + session.id" :title="session.title" @click="closeMobile">
                  <span class="min-w-0 flex-1 truncate">{{ session.title }}</span>
                  <span class="shrink-0 text-[11.5px] text-muted-foreground tabular-nums pointer-fine:group-hover/menu-item:opacity-0 pointer-fine:group-focus-within/menu-item:opacity-0">
                    <ShieldQuestionIcon
                      v-if="status === 'awaiting_confirmation'" role="img" aria-label="待确认"
                      class="text-[color:var(--workspace-warning)]"
                    />
                    <LoaderCircleIcon
                      v-else-if="status === 'running'" role="img" aria-label="执行中"
                      class="motion-safe:animate-spin"
                    />
                    <time v-else aria-hidden="true" class="pointer-coarse:hidden" :datetime="session.updated_at">{{ time }}</time>
                  </span>
                </RouterLink>
              </SidebarMenuButton>
              <SidebarMenuAction
                class="inset-y-0! right-0 my-auto size-8 text-muted-foreground hover:text-destructive focus-visible:text-destructive after:hidden pointer-coarse:size-11 pointer-fine:opacity-0 group-hover/menu-item:opacity-100! group-focus-within/menu-item:opacity-100!"
                :aria-label="'删除对话「' + session.title + '」'"
                title="删除对话"
                @click="askDelete(session, $event)"
              >
                <Trash2Icon />
              </SidebarMenuAction>
            </SidebarMenuItem>
          </SidebarMenu>
          <p v-if="!sessions.sessions.length && !sessions.listFailed" class="px-2.5 py-1 text-xs text-muted-foreground">
            还没有对话
          </p>
        </SidebarGroupContent>
      </SidebarGroup>
    </SidebarContent>

    <SidebarFooter class="p-2.5">
      <DropdownMenu>
        <DropdownMenuTrigger as-child>
          <SidebarMenuButton
            size="lg" class="h-11 gap-2.5 rounded-xl px-2 text-[13.5px] font-medium"
            aria-label="本地用户，个人菜单"
          >
            <span class="flex size-[29px] shrink-0 items-center justify-center rounded-full bg-(--workspace-action)/15 text-(--workspace-action)">
              <UserRoundIcon />
            </span>
            本地用户
            <ChevronsUpDownIcon class="ml-auto text-muted-foreground" />
          </SidebarMenuButton>
        </DropdownMenuTrigger>
        <DropdownMenuContent side="top" align="start" class="w-52 rounded-xl p-1.5">
          <DropdownMenuItem as-child>
            <RouterLink to="/settings/model" @click="closeMobile"><SettingsIcon />设置</RouterLink>
          </DropdownMenuItem>
          <DropdownMenuItem @select="showHelp"><CircleHelpIcon />帮助与支持</DropdownMenuItem>
          <DropdownMenuSeparator />
          <DropdownMenuLabel>今日使用情况</DropdownMenuLabel>
          <div class="grid gap-1 px-2 pb-2 text-xs tabular-nums text-muted-foreground">
            <template v-if="sessions.usage">
              <div class="flex justify-between">
                <span>运行 {{ sessions.usage.runs }} 次</span>
                <span>{{ formatTokens(sessions.usage.input_tokens + sessions.usage.output_tokens) }} tokens</span>
              </div>
              <span>预估费用 {{ formatCost(sessions.usage.cost_cny) }}</span>
            </template>
            <span v-else>暂无用量数据</span>
          </div>
        </DropdownMenuContent>
      </DropdownMenu>
      <p v-if="sessions.backendOnline === false" class="flex items-center gap-1.5 px-2 text-xs text-destructive">
        <TriangleAlertIcon class="size-3.5" />后端未连接
      </p>
      <RouterLink
        v-else-if="sessions.llmConfigured === false"
        to="/settings/model"
        class="flex items-center gap-1.5 px-2 text-xs text-muted-foreground hover:underline"
        @click="closeMobile"
      >
        <TriangleAlertIcon class="size-3.5" />未配置 API Key
      </RouterLink>
    </SidebarFooter>

    <!-- 移动导航本身是 Sheet，确认框要在它的弹层内挂载。 -->
    <Dialog :open="!!pendingDelete" @update:open="value => { if (!value && !deleting) pendingDelete = null }">
      <DialogContent @close-auto-focus="restoreDeleteFocus">
        <DialogHeader>
          <DialogTitle>删除对话？</DialogTitle>
          <DialogDescription class="wrap-anywhere">
            「{{ pendingDelete?.title }}」将被永久删除。
          </DialogDescription>
        </DialogHeader>
        <div class="flex justify-end gap-2">
          <DialogClose as-child><Button variant="outline" :disabled="deleting">取消</Button></DialogClose>
          <Button variant="destructive" :disabled="deleting" @click="removeSession">
            {{ deleting ? '删除中…' : '删除' }}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  </Sidebar>
</template>

<style scoped>
.nav-link {
  height: 36px;
  gap: 11px;
  padding-inline: 10px;
  border-radius: 8px;
  font-size: 13.5px;
}

@media (pointer: coarse) {
  .nav-link { height: 44px; }
}
</style>
