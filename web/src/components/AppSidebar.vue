<script setup lang="ts">
import {
  ActivityIcon,
  BlocksIcon,
  CalendarClockIcon,
  ChevronsUpDownIcon,
  CircleHelpIcon,
  MessageSquareIcon,
  MoonIcon,
  SettingsIcon,
  SquarePenIcon,
  SunIcon,
  Trash2Icon,
  TriangleAlertIcon,
} from '@lucide/vue'
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { toast } from 'vue-sonner'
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
import { useTheme } from '@/composables/useTheme'
import { formatCost, formatTokens } from '@/lib/format'
import type { ChatSession } from '@/lib/types'
import { useChatStore } from '@/stores/chat'
import { useSessionsStore } from '@/stores/sessions'

const route = useRoute()
const router = useRouter()
const sessions = useSessionsStore()
const chat = useChatStore()
const { isDark, toggle } = useTheme()
const { isMobile, open, setOpenMobile } = useSidebar()
const compact = computed(() => !isMobile.value && !open.value)
const initial = computed(() => sessions.agentName.slice(0, 1) || 'V')
const pendingDelete = ref<ChatSession | null>(null)
const deleting = ref(false)
const inRuns = computed(() => route.path.startsWith('/settings/runs'))
const places = [
  { to: '/skills', label: '技能', icon: BlocksIcon },
  { to: '/schedules', label: '定时任务', icon: CalendarClockIcon },
  { to: '/settings/runs', label: '运行记录', icon: ActivityIcon },
]

function closeMobile() {
  setOpenMobile(false)
}

watch(() => route.fullPath, closeMobile)
watch(isMobile, closeMobile)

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
  <Sidebar collapsible="icon">
    <SidebarHeader class="flex-row items-center gap-2.5 py-4 group-data-[collapsible=icon]:justify-center">
      <template v-if="!compact">
        <span class="ml-2 flex size-7 shrink-0 items-center justify-center rounded-lg bg-sidebar-primary text-sm font-semibold text-sidebar-primary-foreground">
          {{ initial }}
        </span>
        <span class="min-w-0 flex-1 truncate font-semibold tracking-tight">{{ sessions.agentName }}</span>
      </template>
      <SidebarTrigger
        :aria-label="isMobile ? '关闭导航' : compact ? '展开侧栏' : '收起侧栏'"
        :title="isMobile ? '关闭导航' : compact ? '展开侧栏' : '收起侧栏'"
      />
    </SidebarHeader>
    <SidebarGroup class="pt-0">
      <nav aria-label="主导航">
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton as-child :is-active="route.name === 'home'" tooltip="新对话">
              <RouterLink to="/" @click="chat.reset(); closeMobile()">
                <SquarePenIcon /><span>新对话</span>
              </RouterLink>
            </SidebarMenuButton>
          </SidebarMenuItem>
          <SidebarMenuItem v-for="place in places" :key="place.to">
            <SidebarMenuButton as-child :is-active="route.path.startsWith(place.to)" :tooltip="place.label">
              <RouterLink :to="place.to" @click="closeMobile">
                <component :is="place.icon" /><span>{{ place.label }}</span>
              </RouterLink>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </nav>
    </SidebarGroup>

    <SidebarContent class="group-data-[collapsible=icon]:overflow-y-auto">
      <SidebarGroup>
        <SidebarGroupLabel>最近对话</SidebarGroupLabel>
        <SidebarGroupContent>
          <SidebarMenu>
            <SidebarMenuItem v-for="session in sessions.sessions" :key="session.id">
              <SidebarMenuButton
                as-child
                :is-active="route.name === 'chat' && route.params.id === session.id"
                :tooltip="session.title"
              >
                <RouterLink :to="'/c/' + session.id" :title="session.title" @click="closeMobile">
                  <MessageSquareIcon class="text-muted-foreground" />
                  <span>{{ session.title }}</span>
                </RouterLink>
              </SidebarMenuButton>
              <SidebarMenuAction
                show-on-hover
                :aria-label="'删除对话「' + session.title + '」'"
                title="删除对话"
                @click="pendingDelete = session"
              >
                <Trash2Icon />
              </SidebarMenuAction>
            </SidebarMenuItem>
          </SidebarMenu>
          <p v-if="!sessions.sessions.length && !compact" class="px-2 text-xs text-muted-foreground">
            还没有对话
          </p>
        </SidebarGroupContent>
      </SidebarGroup>
    </SidebarContent>

    <SidebarFooter>
      <SidebarMenu>
        <SidebarMenuItem>
          <SidebarMenuButton as-child :is-active="route.path.startsWith('/settings/') && !inRuns" tooltip="设置">
            <RouterLink to="/settings/model" @click="closeMobile">
              <SettingsIcon /><span>设置</span>
            </RouterLink>
          </SidebarMenuButton>
        </SidebarMenuItem>
      </SidebarMenu>
      <div class="flex items-center gap-1 border-t pt-2 group-data-[collapsible=icon]:flex-col">
        <DropdownMenu>
          <DropdownMenuTrigger as-child>
            <SidebarMenuButton size="lg" class="min-w-0 flex-1" :aria-label="sessions.agentName + ' 使用情况和帮助'">
              <span class="flex size-8 shrink-0 items-center justify-center rounded-full bg-sidebar-primary font-medium text-sidebar-primary-foreground">
                {{ initial }}
              </span>
              <span v-if="!compact" class="truncate font-medium">{{ sessions.agentName }}</span>
              <ChevronsUpDownIcon v-if="!compact" class="ml-auto text-muted-foreground" />
            </SidebarMenuButton>
          </DropdownMenuTrigger>
          <DropdownMenuContent :side="compact ? 'right' : 'top'" align="start" class="w-56">
            <DropdownMenuLabel>今日使用情况</DropdownMenuLabel>
            <div class="grid gap-1 px-2 pb-2 text-sm tabular-nums">
              <template v-if="sessions.usage">
                <div class="flex justify-between">
                  <span>运行 {{ sessions.usage.runs }} 次</span>
                  <span>{{ formatTokens(sessions.usage.input_tokens + sessions.usage.output_tokens) }} tokens</span>
                </div>
                <span>预估费用 {{ formatCost(sessions.usage.cost_cny) }}</span>
              </template>
              <span v-else>暂无用量数据</span>
            </div>
            <DropdownMenuSeparator />
            <DropdownMenuItem as-child>
              <RouterLink to="/settings/runs" @click="closeMobile"><ActivityIcon />查看运行记录</RouterLink>
            </DropdownMenuItem>
            <DropdownMenuItem @select="showHelp"><CircleHelpIcon />帮助与支持</DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
        <Button
          size="icon-sm"
          variant="ghost"
          :aria-label="isDark ? '切换到浅色' : '切换到深色'"
          :title="isDark ? '切换到浅色' : '切换到深色'"
          @click="toggle"
        >
          <SunIcon v-if="isDark" /><MoonIcon v-else />
        </Button>
      </div>
      <p v-if="!compact && sessions.backendOnline === false" class="flex items-center gap-1.5 px-2 text-xs text-destructive">
        <TriangleAlertIcon class="size-3.5" />后端未连接
      </p>
      <RouterLink
        v-else-if="!compact && sessions.llmConfigured === false"
        to="/settings/model"
        class="flex items-center gap-1.5 px-2 text-xs text-muted-foreground hover:underline"
        @click="closeMobile"
      >
        <TriangleAlertIcon class="size-3.5" />未配置 API Key
      </RouterLink>
    </SidebarFooter>
  </Sidebar>

  <Dialog :open="!!pendingDelete" @update:open="value => { if (!value && !deleting) pendingDelete = null }">
    <DialogContent>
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
</template>
