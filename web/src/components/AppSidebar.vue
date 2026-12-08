<script setup lang="ts">
import {
  BlocksIcon,
  CalendarClockIcon,
  ChevronDownIcon,
  ChevronsUpDownIcon,
  CircleHelpIcon,
  LoaderCircleIcon,
  MessageSquareIcon,
  PanelLeftCloseIcon,
  PanelLeftOpenIcon,
  SettingsIcon,
  SquarePenIcon,
  Trash2Icon,
  TriangleAlertIcon,
} from '@lucide/vue'
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { toast } from 'vue-sonner'
import { Avatar, AvatarFallback } from '@/components/ui/avatar'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Progress } from '@/components/ui/progress'
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuAction,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarProvider,
} from '@/components/ui/sidebar'
import { directMode } from '@/lib/agui'
import { formatCost, formatTokens } from '@/lib/format'
import type { ChatSession, RunStatus } from '@/lib/types'
import { cn } from '@/lib/utils'
import { useChatStore } from '@/stores/chat'
import { useSessionsStore } from '@/stores/sessions'

const DAILY_BUDGET_CNY = 1

const route = useRoute()
const router = useRouter()
const sessions = useSessionsStore()
const chat = useChatStore()
const accountOpen = ref(false)
const usageOpen = ref(false)
const collapsed = ref(localStorage.getItem('valet-sidebar') === 'collapsed')
const agentName = computed(() => sessions.agentName)
const agentInitial = computed(() => agentName.value.slice(0, 1) || 'A')

function onSidebarOpen(open: boolean) {
  collapsed.value = !open
  localStorage.setItem('valet-sidebar', collapsed.value ? 'collapsed' : 'expanded')
  if (collapsed.value) {
    accountOpen.value = false
    usageOpen.value = false
  }
}

function toggleSidebar() {
  onSidebarOpen(collapsed.value)
}

const budgetLabel = computed(() => `${Math.round(budgetPct.value)}%`)

function onAccountOpen(open: boolean) {
  accountOpen.value = open
  if (!open) usageOpen.value = false
}

function openSettings() {
  accountOpen.value = false
  usageOpen.value = false
  router.push('/settings/model')
}

function showHelp() {
  accountOpen.value = false
  toast.message('在「设置」里填写接口地址、API Key 和模型名称。')
}

const budgetPct = computed(() =>
  Math.min(100, ((sessions.usage?.cost_cny ?? 0) / DAILY_BUDGET_CNY) * 100),
)

async function removeSession(id: string) {
  try {
    await sessions.remove(id)
    if (chat.sessionId === id) {
      chat.reset()
      router.push('/')
    }
  } catch {
    toast.error('删除失败')
  }
}

const TASK_STATUS: Record<RunStatus, string> = {
  running: '进行中',
  awaiting_confirmation: '待确认',
  completed: '已完成',
  failed: '失败',
  cancelled: '已取消',
}

function taskStatus(session: ChatSession): RunStatus | null {
  if (chat.sessionId === session.id && chat.pending) return 'awaiting_confirmation'
  if (chat.sessionId === session.id && chat.busy) return 'running'
  return session.status ?? null
}

let statusTimer: ReturnType<typeof setInterval> | undefined
onMounted(() => {
  statusTimer = setInterval(() => {
    const active = sessions.sessions.some((session) => {
      const status = taskStatus(session)
      return status === 'running' || status === 'awaiting_confirmation'
    })
    if (active) void sessions.refresh()
  }, 1500)
})
onUnmounted(() => clearInterval(statusTimer))

const places = [
  { to: '/skills', label: '技能', icon: BlocksIcon },
  ...(directMode ? [] : [
    { to: '/schedules', label: '定时任务', icon: CalendarClockIcon },
  ]),
]
</script>

<template>
  <SidebarProvider
    :open="!collapsed"
    :persist-cookie="false"
    :keyboard-shortcut="false"
    class="h-full min-h-0 shrink-0"
    :style="{ width: collapsed ? '4rem' : '15rem', minHeight: '0' }"
    @update:open="onSidebarOpen"
  >
    <Sidebar
      collapsible="none"
      class="h-full min-h-0 border-r bg-sidebar text-sidebar-foreground transition-[width] duration-200"
      :style="{ width: collapsed ? '4rem' : '15rem' }"
    >
      <SidebarHeader :class="collapsed ? 'items-center' : ''">
        <div :class="cn('flex items-center gap-2.5', collapsed ? 'justify-center' : '')">
          <div v-if="!collapsed" class="flex size-7 items-center justify-center rounded-lg bg-foreground text-background">
            <span class="text-[13px] font-bold">{{ agentInitial }}</span>
          </div>
          <span v-if="!collapsed" class="text-[15px] font-semibold tracking-tight">{{ agentName }}</span>
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            :class="cn(!collapsed && 'ml-auto')"
            :title="collapsed ? '展开侧边栏' : '收起侧边栏'"
            @click="toggleSidebar"
          >
            <PanelLeftOpenIcon v-if="collapsed" />
            <PanelLeftCloseIcon v-else />
          </Button>
        </div>
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton
              as-child
              :is-active="route.path === '/'"
              :tooltip="collapsed ? '新任务' : undefined"
              :class="collapsed ? 'justify-center' : ''"
            >
              <RouterLink to="/" title="新任务" @click="chat.reset()">
                <SquarePenIcon />
                <span v-if="!collapsed">新任务</span>
              </RouterLink>
            </SidebarMenuButton>
          </SidebarMenuItem>
          <SidebarMenuItem v-for="item in places" :key="item.to">
            <SidebarMenuButton
              as-child
              :is-active="route.path === item.to"
              :tooltip="collapsed ? item.label : undefined"
              :class="collapsed ? 'justify-center' : ''"
            >
              <RouterLink :to="item.to" :title="item.label">
                <component :is="item.icon" />
                <span v-if="!collapsed">{{ item.label }}</span>
              </RouterLink>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>

      <SidebarContent>
        <SidebarGroup>
          <SidebarGroupLabel v-if="!collapsed" class="h-auto px-2.5 pb-1 text-[11px] font-semibold tracking-wider">
            任务
          </SidebarGroupLabel>
          <SidebarMenu>
            <SidebarMenuItem v-for="s in sessions.sessions" :key="s.id">
              <SidebarMenuButton
                as-child
                :is-active="route.params.id === s.id"
                class="h-auto items-start py-1.5"
                :class="collapsed ? 'justify-center px-0' : 'pr-8'"
                :tooltip="collapsed ? s.title : undefined"
              >
                <RouterLink
                  :to="`/c/${s.id}`"
                  :title="taskStatus(s) ? `${s.title} · ${TASK_STATUS[taskStatus(s)!]}` : s.title"
                >
                  <LoaderCircleIcon v-if="!collapsed && taskStatus(s) === 'running'" class="mt-0.5 size-3.5 shrink-0 animate-spin" />
                  <span v-else-if="collapsed" class="text-[12px] font-medium">{{ s.title.trim().slice(0, 1) || '…' }}</span>
                  <MessageSquareIcon v-else class="mt-0.5 size-3.5 shrink-0 opacity-60" />
                  <span v-if="!collapsed" class="min-w-0">
                    <span class="block truncate">{{ s.title }}</span>
                    <span
                      v-if="taskStatus(s)"
                      :class="cn(
                        'block text-[11px] leading-4 font-normal',
                        taskStatus(s) === 'failed' ? 'text-destructive' : 'text-muted-foreground',
                      )"
                    >
                      {{ TASK_STATUS[taskStatus(s)!] }}
                    </span>
                  </span>
                </RouterLink>
              </SidebarMenuButton>
              <SidebarMenuAction
                v-if="!collapsed"
                show-on-hover
                title="删除对话"
                class="top-1/2 -translate-y-1/2"
                @click.stop="removeSession(s.id)"
              >
                <Trash2Icon class="size-3.5" />
              </SidebarMenuAction>
            </SidebarMenuItem>
          </SidebarMenu>
          <p v-if="!sessions.sessions.length && !collapsed" class="px-2.5 py-2 text-xs text-muted-foreground">
            还没有任务
          </p>
        </SidebarGroup>
      </SidebarContent>

      <SidebarFooter>
        <DropdownMenu :open="accountOpen" @update:open="onAccountOpen">
          <DropdownMenuTrigger as-child>
            <button
              type="button"
              :class="cn(
                'flex w-full items-center gap-2.5 rounded-xl py-1.5 text-left hover:bg-background',
                collapsed ? 'justify-center px-0' : 'px-1.5',
              )"
              :title="collapsed ? agentName : undefined"
            >
              <Avatar>
                <AvatarFallback class="bg-sky-100 text-[13px] font-semibold text-sky-700">
                  {{ agentInitial }}
                </AvatarFallback>
              </Avatar>
              <span v-if="!collapsed" class="min-w-0 flex-1">
                <span class="block truncate text-[13px] font-semibold leading-5">{{ agentName }}</span>
              </span>
              <ChevronsUpDownIcon v-if="!collapsed" class="size-3.5 shrink-0 text-muted-foreground" />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent
            :side="collapsed ? 'right' : 'top'"
            :align="collapsed ? 'end' : 'start'"
            class="w-56"
          >
            <div v-if="!directMode" class="p-1">
              <button
                type="button"
                class="flex w-full items-center gap-2.5 rounded-sm px-2 py-2 text-left text-[13px] hover:bg-accent"
                @click="usageOpen = !usageOpen"
              >
                <MessageSquareIcon class="size-4 text-muted-foreground" />
                <span class="flex-1">使用情况</span>
                <span class="tabular-nums text-muted-foreground">{{ budgetLabel }}</span>
                <ChevronDownIcon :class="cn('size-3.5 text-muted-foreground transition-transform', usageOpen && 'rotate-180')" />
              </button>
              <div v-if="usageOpen" class="space-y-2 px-2 py-2 text-[12px] text-muted-foreground">
                <Progress :model-value="budgetPct" class="h-1.5" />
                <div class="flex justify-between tabular-nums">
                  <span>{{ sessions.usage?.runs ?? 0 }} 次运行</span>
                  <span>{{ formatCost(sessions.usage?.cost_cny ?? 0) }}</span>
                </div>
                <div class="flex justify-between tabular-nums">
                  <span>
                    {{ formatTokens((sessions.usage?.input_tokens ?? 0) + (sessions.usage?.output_tokens ?? 0)) }} tokens
                  </span>
                  <span>按 ¥{{ DAILY_BUDGET_CNY }} 计</span>
                </div>
              </div>
            </div>
            <DropdownMenuItem @select="openSettings">
              <SettingsIcon class="text-muted-foreground" />
              设置
            </DropdownMenuItem>
            <DropdownMenuItem class="text-muted-foreground" @select="showHelp">
              <CircleHelpIcon />
              帮助与支持
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>

        <p
          v-if="!collapsed && sessions.backendOnline === false"
          class="flex items-center gap-1.5 px-1.5 text-[11px] text-destructive"
        >
          <TriangleAlertIcon class="size-3 shrink-0" />
          后端未连接
        </p>
      </SidebarFooter>
    </Sidebar>
  </SidebarProvider>
</template>
