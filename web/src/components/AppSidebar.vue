<script setup lang="ts">
import {
  BlocksIcon,
  CalendarClockIcon,
  ChevronRightIcon,
  ChevronsUpDownIcon,
  LoaderCircleIcon,
  SettingsIcon,
  ShieldQuestionIcon,
  SquarePenIcon,
  Trash2Icon,
  TriangleAlertIcon,
  UserRoundIcon,
} from '@lucide/vue'
import { useEventListener } from '@vueuse/core'
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { toast } from 'vue-sonner'
import RecentSessionSearch from '@/components/RecentSessionSearch.vue'
import { Button } from '@/components/ui/button'
import {
  Dialog, DialogClose, DialogContent, DialogDescription, DialogHeader, DialogTitle,
} from '@/components/ui/dialog'
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import {
  Sidebar, SidebarContent, SidebarFooter, SidebarGroup, SidebarGroupContent,
  SidebarGroupLabel, SidebarHeader, SidebarMenu, SidebarMenuAction,
  SidebarMenuButton, SidebarMenuItem, SidebarTrigger, useSidebar,
} from '@/components/ui/sidebar'
import { useOpenSettings } from '@/composables/useSettings'
import { latestSessionRuns, sessionStamp } from '@/lib/recentSessions'
import { settingsSection } from '@/lib/settings'
import { keys, workspaceShortcut } from '@/lib/shortcuts'
import type { ChatSession } from '@/lib/types'
import { useChatStore } from '@/stores/chat'
import { useSessionsStore } from '@/stores/sessions'
import { useTraceStore } from '@/stores/traces'
import { useWorkspaceTabsStore } from '@/stores/workspaceTabs'

const route = useRoute()
const router = useRouter()
const sessions = useSessionsStore()
const chat = useChatStore()
const traces = useTraceStore()
const workspaceTabs = useWorkspaceTabsStore()
const { isMobile, openMobile, setOpenMobile, toggleSidebar } = useSidebar()
const openSettings = useOpenSettings()
const commandLabel = /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘' : 'Ctrl'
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

const recent = computed(() => chat.recentSessions.map(session => ({
  session,
  status: sessionStatus(session.id),
  label: chat.sessionLabel(session.id),
  creating: chat.isCreating(session.id),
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
    workspaceTabs.forget(session.id)
    pendingDelete.value = null
    if (route.name === 'chat' && route.params.id === session.id) await router.push('/')
  } catch {
    toast.error('删除失败，请重试')
  } finally {
    deleting.value = false
  }
}

useEventListener('keydown', async (event: KeyboardEvent) => {
  const action = workspaceShortcut(event)
  if (!action) return
  event.preventDefault()
  // 弹层打开时不操作背后的工作台。移动导航本身可以用同一个快捷键收起。
  if (event.repeat || settingsSection(route)) return
  if (document.querySelector('[role="dialog"]:not([data-mobile="true"]), [role="menu"], [role="listbox"], [role="alertdialog"]')) return
  if (openMobile.value) {
    if (action === 'sidebar') closeMobile()
    return
  }
  if (action === 'sidebar') {
    // 焦点在即将隐藏的侧栏中时，复用开关自身的焦点交接。正在编辑则原地保留光标。
    if (isMobile.value && document.activeElement === document.body) {
      document.querySelector<HTMLElement>('main [data-sidebar="trigger"]')?.focus()
    }
    if (document.activeElement?.closest('[data-slot="sidebar"], [data-sidebar="trigger"]')) {
      document.querySelector<HTMLElement>('[data-sidebar="trigger"]:not([inert] *)')?.click()
    } else toggleSidebar()
    return
  }
  await router.push('/')
  if (route.name === 'home') chat.focusNewChat = true
})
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
              <RouterLink to="/" aria-keyshortcuts="Meta+K Control+K" @click="closeMobile">
                <SquarePenIcon /><span>新对话</span>
                <span v-if="chat.sessionLabel(null)" class="ml-auto text-xs text-(--workspace-action)">草稿</span>
                <span v-else aria-hidden="true" class="ml-auto text-xs text-muted-foreground pointer-coarse:hidden">{{ commandLabel }} {{ keys.newChat }}</span>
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
            <SidebarMenuItem v-for="{ session, status, label, creating, time } in recent" :key="session.id">
              <SidebarMenuButton
                as-child
                :is-active="route.name === 'chat' && route.params.id === session.id"
                class="h-[35px] gap-1 rounded-lg px-2.5 text-[13px] pointer-coarse:h-11 pointer-coarse:pr-11!"
                :class="label ? 'pr-9!' : 'pr-2.5!'"
              >
                <RouterLink :to="'/c/' + session.id" :title="session.title" @click="closeMobile">
                  <span class="min-w-0 flex-1 truncate">{{ session.title }}</span>
                  <span v-if="label" class="shrink-0 text-[11.5px] text-(--workspace-action)">{{ label }}</span>
                  <span class="shrink-0 text-[11.5px] text-muted-foreground tabular-nums pointer-fine:group-hover/menu-item:opacity-0 pointer-fine:group-focus-within/menu-item:opacity-0">
                    <ShieldQuestionIcon
                      v-if="status === 'awaiting_confirmation'" role="img" aria-label="待确认"
                      class="text-[color:var(--workspace-warning)]"
                    />
                    <LoaderCircleIcon
                      v-else-if="status === 'running'" role="img" aria-label="执行中"
                      class="motion-safe:animate-spin"
                    />
                    <time v-else-if="!label" aria-hidden="true" class="pointer-coarse:hidden" :datetime="session.updated_at">{{ time }}</time>
                  </span>
                </RouterLink>
              </SidebarMenuButton>
              <SidebarMenuAction
                class="inset-y-0! right-0 my-auto size-8 text-muted-foreground hover:text-destructive focus-visible:text-destructive after:hidden pointer-coarse:size-11 pointer-fine:opacity-0 group-hover/menu-item:opacity-100! group-focus-within/menu-item:opacity-100!"
                :aria-label="'删除对话「' + session.title + '」'"
                :disabled="creating"
                :title="creating ? '创建完成后可删除' : '删除对话'"
                @click="askDelete(session, $event)"
              >
                <Trash2Icon />
              </SidebarMenuAction>
            </SidebarMenuItem>
          </SidebarMenu>
          <p v-if="!recent.length && !sessions.listFailed" class="px-2.5 py-1 text-xs text-muted-foreground">
            还没有对话
          </p>
        </SidebarGroupContent>
      </SidebarGroup>
    </SidebarContent>

    <SidebarFooter class="p-2.5">
      <DropdownMenu :modal="false">
        <DropdownMenuTrigger as-child>
          <SidebarMenuButton
            size="lg" class="h-11 gap-2.5 rounded-xl px-2 text-[13.5px] font-medium"
            data-settings-trigger="account" aria-label="本地用户，个人菜单"
          >
            <span class="flex size-[29px] shrink-0 items-center justify-center rounded-full bg-(--workspace-action)/15 text-(--workspace-action)">
              <UserRoundIcon />
            </span>
            本地用户
            <ChevronsUpDownIcon class="ml-auto text-muted-foreground" />
          </SidebarMenuButton>
        </DropdownMenuTrigger>
        <DropdownMenuContent side="top" align="start" :side-offset="8" class="rounded-[13px] p-[5px] shadow-lg dark:bg-muted">
          <DropdownMenuItem class="h-[37px] gap-2.5 rounded-lg px-2.5 text-[13px] pointer-coarse:h-11" @select="openSettings('account')">
            <SettingsIcon />设置<ChevronRightIcon class="ml-auto size-3.5 text-muted-foreground" />
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <p v-if="sessions.backendOnline === false" class="flex items-center gap-1.5 px-2 text-xs text-destructive">
        <TriangleAlertIcon class="size-3.5" />后端未连接
      </p>
      <button
        v-else-if="sessions.llmConfigured === false"
        type="button" data-settings-trigger="sidebar"
        class="flex items-center gap-1.5 px-2 text-xs text-muted-foreground hover:underline"
        @click="openSettings('sidebar')"
      >
        <TriangleAlertIcon class="size-3.5" />未配置 API Key
      </button>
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
