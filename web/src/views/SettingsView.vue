<script setup lang="ts">
import { CircleAlertIcon, CircleCheckIcon, InfoIcon, KeyboardIcon, LoaderCircleIcon, PlugIcon, PlugZapIcon, SlidersHorizontalIcon, SunMoonIcon, WrenchIcon, XIcon } from '@lucide/vue'
import { storeToRefs } from 'pinia'
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { toast } from 'vue-sonner'
import ModelConfigDrawer from '@/components/ModelConfigDrawer.vue'
import SettingRow from '@/components/SettingRow.vue'
import SettingsAppearance from '@/components/SettingsAppearance.vue'
import SettingsShortcuts from '@/components/SettingsShortcuts.vue'
import { Button } from '@/components/ui/button'
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { ApiError } from '@/lib/api'
import { changedFields } from '@/lib/modelConfig'
import { sections, settingsLocation, type SettingsSection } from '@/lib/settings'
import { composing } from '@/lib/shortcuts'
import type { AgentConfig } from '@/lib/types'
import { useAgentConfigStore } from '@/stores/agentConfig'
import { useSessionsStore } from '@/stores/sessions'
import ToolsView from '@/views/ToolsView.vue'

const props = defineProps<{ section: typeof sections[number] }>()
const icons = { general: SlidersHorizontalIcon, appearance: SunMoonIcon, model: PlugIcon, tools: WrenchIcon, shortcuts: KeyboardIcon }
const route = useRoute()
const router = useRouter()
const sessions = useSessionsStore()
const settings = useAgentConfigStore()
const { config, providers, saving } = storeToRefs(settings)
const compact = computed(() => props.section.id === 'appearance' || props.section.id === 'shortcuts')
const navigation = ref<HTMLElement>()
const content = ref<HTMLElement>()
const trigger = history.state?.settingsTrigger
const origin = history.state?.settingsOrigin

function select(id: SettingsSection) {
  if (id !== props.section.id) void router.replace(settingsLocation(route, id))
}

function close() {
  // 仅在本应用确实为弹窗新增历史条目时返回。直接打开旧链接不能退到站外。
  if (origin && origin === history.state?.back) router.back()
  else void router.replace(settingsLocation(route))
}

function focusCurrent(event: Event) {
  event.preventDefault()
  navigation.value?.querySelector<HTMLElement>('[aria-current="page"]')?.focus()
}

function restoreFocus(event: Event) {
  event.preventDefault()
  const target = trigger && document.querySelector<HTMLElement>(`[data-settings-trigger="${CSS.escape(trigger)}"]`)
  if (target && !target.closest('[inert], [data-mobile="true"]') && !target.matches(':disabled')) {
    target.focus({ preventScroll: true })
    return
  }
  const fallback = document.querySelector<HTMLElement>('main [data-sidebar="trigger"], textarea[aria-label="消息"]:enabled')
    ?? document.querySelector<HTMLElement>('[data-settings-trigger="account"]:not([inert] *)')
  fallback?.focus({ preventScroll: true })
}

function generalFields(config: AgentConfig) {
  return {
    temperature: config.temperature,
    max_steps: config.max_steps,
    run_timeout_s: config.run_timeout_s,
    stream_idle_s: config.stream_idle_s,
    max_consecutive_failures: config.max_consecutive_failures,
    system_prompt: config.system_prompt,
  }
}

const general = ref<ReturnType<typeof generalFields>>()
const generalSnapshot = ref<ReturnType<typeof generalFields>>()
const generalChanges = computed(() => general.value && generalSnapshot.value
  ? changedFields(generalSnapshot.value, general.value) : {})
const modelSnapshot = ref<AgentConfig>()
const modelForm = ref<InstanceType<typeof ModelConfigDrawer>>()
const loadFailed = ref(false)
const loading = ref(false)
const catalogFailed = ref(false)
const currentProvider = computed(() => providers.value.find(item => item.id === config.value?.provider))
const currentModel = computed(() =>
  currentProvider.value?.models.find(item => item.id === config.value?.model)?.label || config.value?.model,
)
const modelUnavailable = computed(() => catalogFailed.value || (!!modelSnapshot.value && providers.value.length > 0 &&
  !providers.value.some(item => item.id === modelSnapshot.value?.provider)))

async function load() {
  if (loading.value) return
  loading.value = true
  loadFailed.value = false
  try {
    const initial = await settings.load()
    generalSnapshot.value = generalFields(initial)
    general.value = { ...generalSnapshot.value }
  } catch {
    loadFailed.value = true
  } finally {
    loading.value = false
  }
}

async function loadCatalog() {
  catalogFailed.value = false
  try {
    await settings.loadProviders()
    catalogFailed.value = !providers.value.length
  } catch {
    catalogFailed.value = true
  }
}

// 外观和快捷键可离线查看。使用现成的配置摘要，首次访问可编辑页才建立表单草稿。
if (!providers.value.length && sessions.llmConfigured && props.section.id !== 'model') void loadCatalog()
if (!config.value && sessions.llmConfigured && compact.value) void load()
watch(() => props.section.id, id => {
  content.value?.scrollTo(0, 0)
  if (!compact.value && !general.value) void load()
  if (id === 'model' && !providers.value.length) void loadCatalog()
}, { immediate: true })

// 工具和通用设置保存后，不能用新返回的完整配置覆盖正在编辑的模型。
watch([() => props.section.id, general], ([id, fields]) => {
  if (id === 'model' && fields && config.value) modelSnapshot.value ??= config.value
}, { immediate: true })

async function saveGeneral() {
  try {
    const saved = await settings.save(generalChanges.value)
    if (!saved) return
    generalSnapshot.value = generalFields(saved)
    general.value = { ...generalSnapshot.value }
    toast.success('通用设置已保存')
  } catch (error) {
    toast.error(error instanceof ApiError ? error.message : '保存失败')
  }
}

function modelSaved(saved: AgentConfig) {
  modelSnapshot.value = saved
  if (!sessions.backendOnline || !sessions.llmConfigured) {
    toast.message('设置已保存，请检查连接状态和密钥来源')
    return
  }
  toast.success('已保存模型设置，下一轮运行生效')
  if (props.section.id === 'model' && !Object.keys(generalChanges.value).length) close()
}

async function toggleTool(name: string, enabled: boolean) {
  try {
    await settings.setTool(name, enabled)
  } catch {
    toast.error('工具设置保存失败，请重试')
  }
}
</script>

<template>
  <Dialog open @update:open="value => { if (!value) close() }">
    <DialogContent
      :show-close-button="false" :class="['settings-dialog', { compact }]"
      @open-auto-focus="focusCurrent" @close-auto-focus="restoreFocus"
      @escape-key-down="event => { if (composing(event)) event.preventDefault() }"
    >
      <aside class="settings-sidebar">
        <DialogTitle class="settings-label">设置</DialogTitle>
        <DialogDescription class="sr-only">选择设置分类。按 Esc 关闭设置。</DialogDescription>
        <nav ref="navigation" aria-label="设置分类">
          <button
            v-for="item in sections" :key="item.id" type="button"
            :aria-current="section.id === item.id ? 'page' : undefined"
            :data-section="item.id" @click="select(item.id)"
          >
            <component :is="icons[item.id]" class="size-4" />{{ item.label }}
          </button>
        </nav>
        <div v-if="config && sessions.llmConfigured && sessions.backendOnline" class="settings-summary">
          <span>当前使用</span>
          <strong>{{ currentProvider?.name || config.provider }}</strong>
          <span>{{ currentModel }}</span>
        </div>
      </aside>

      <section class="settings-page" :data-page="section.id" aria-labelledby="section-title">
        <header>
          <h2 id="section-title">{{ section.title }}</h2>
          <DialogClose as-child>
            <Button variant="ghost" size="icon-sm" class="text-muted-foreground pointer-coarse:size-11" aria-label="关闭设置">
              <XIcon />
            </Button>
          </DialogClose>
        </header>

        <div ref="content" class="settings-body @container">
          <SettingsAppearance v-if="section.id === 'appearance'" />
          <SettingsShortcuts v-else-if="section.id === 'shortcuts'" />
          <div v-else-if="loadFailed || (section.id === 'model' && modelUnavailable)" role="alert" class="flex items-center gap-3">
            <p class="text-destructive">{{ loadFailed ? '设置加载失败' : '供应商目录加载失败' }}</p>
            <Button variant="outline" @click="loadFailed ? load() : loadCatalog()">重试</Button>
          </div>
          <p v-else-if="!general || (section.id === 'model' && !providers.length)" role="status" class="text-muted-foreground">加载中…</p>
          <form v-if="section.id === 'general' && general" id="general-settings" @submit.prevent="saveGeneral">
            <h2 class="mb-4 text-sm font-medium">运行参数</h2>
            <fieldset :disabled="saving" class="min-w-0 divide-y rounded-xl border">
              <SettingRow control="temperature" label="采样温度" hint="使用工具时建议设为 0 到 0.3。">
                <Input id="temperature" v-model.number="general.temperature" type="number" min="0" max="2" step="any" required />
              </SettingRow>
              <SettingRow control="max-steps" label="最大步数" hint="单次运行最多调用模型的次数。">
                <Input id="max-steps" v-model.number="general.max_steps" type="number" min="1" max="20" required />
              </SettingRow>
              <SettingRow control="run-timeout" label="运行上限（秒）" hint="到达上限后停止调用工具，用已有结果完成回答。">
                <Input id="run-timeout" v-model.number="general.run_timeout_s" type="number" min="1" max="3600" required />
              </SettingRow>
              <SettingRow control="stream-idle" label="空闲超时（秒）" hint="模型连续多久没有输出后结束等待。">
                <Input id="stream-idle" v-model.number="general.stream_idle_s" type="number" min="1" max="300" required />
              </SettingRow>
              <SettingRow control="max-failures" label="连续失败上限" hint="工具连续失败多少次后停止运行。">
                <Input id="max-failures" v-model.number="general.max_consecutive_failures" type="number" min="1" max="10" required />
              </SettingRow>
              <div class="space-y-3 p-4">
                <Label for="system-prompt">系统提示词</Label>
                <Textarea id="system-prompt" v-model="general.system_prompt" rows="8" maxlength="8000" class="max-h-96 min-h-40 leading-6" />
              </div>
            </fieldset>
          </form>
          <ModelConfigDrawer
            v-if="modelSnapshot && providers.length && !modelUnavailable" v-show="section.id === 'model'"
            ref="modelForm" :config="modelSnapshot" :providers="providers" :active="section.id === 'model'" @saved="modelSaved"
          />
          <ToolsView
            v-if="section.id === 'tools' && config && general"
            :enabled="config.enabled_tools" :saving="saving" @change="toggleTool"
          />
        </div>

        <footer v-if="section.id === 'general' || section.id === 'model'">
          <p
            v-if="section.id === 'model' && modelForm" role="status" class="connection-status"
            :data-kind="modelForm.notice?.kind"
          >
            <CircleCheckIcon v-if="modelForm.notice?.kind === 'success'" />
            <CircleAlertIcon v-else-if="modelForm.notice?.kind === 'error'" />
            <InfoIcon v-else />
            <span>{{ modelForm.notice?.message || modelForm.hint }}</span>
          </p>
          <Button
            v-if="section.id === 'model'" type="button" variant="outline"
            :disabled="!modelForm?.canSave" @click="modelForm?.testConnection()"
          >
            <LoaderCircleIcon v-if="modelForm?.testing" class="animate-spin" />
            <PlugZapIcon v-else />测试连接
          </Button>
          <Button
            type="submit" :form="`${section.id}-settings`"
            :disabled="saving || !general || (section.id === 'model' ? !modelForm?.canSave : !Object.keys(generalChanges).length)"
          >
            <LoaderCircleIcon v-if="saving" class="animate-spin" />保存
          </Button>
        </footer>
      </section>
    </DialogContent>
  </Dialog>
</template>

<style>
[data-slot="dialog-overlay"]:has(+ .settings-dialog) {
  background: rgb(28 34 48 / 22%);
  backdrop-filter: blur(2.5px);
}

.dark [data-slot="dialog-overlay"]:has(+ .settings-dialog) { background: rgb(7 7 8 / 54%); }

.settings-dialog {
  --inset: 26px;
  --nav-width: 165px;
  width: min(760px, 100% - 28px);
  height: min(602px, 100dvh - 28px);
  max-width: none;
  grid-template-columns: var(--nav-width) minmax(0, 1fr);
  grid-template-rows: minmax(0, 1fr);
  gap: 0;
  padding: 0;
  overflow: hidden;
  border-radius: 18px;
  background: var(--background);
  color: var(--foreground);
  box-shadow: 0 0 0 1px var(--input), 0 14px 55px #0002;
  animation-duration: 160ms;
  /* 分类切换会改变弹窗尺寸，不能在按下和抬起之间移动导航。 */
  transition-property: none;
}

.settings-dialog.compact {
  --nav-width: 155px;
  width: min(725px, 100% - 28px);
  height: min(395px, 100dvh - 28px);
}

.settings-sidebar {
  display: flex;
  flex-direction: column;
  overflow-y: auto;
  overscroll-behavior: contain;
  scrollbar-width: thin;
  padding: 21px 11px 13px;
  background: var(--sidebar);
  box-shadow: inset -1px 0 var(--border);
}

.settings-label {
  margin: 0 12px 19px;
  font-size: 17px;
  font-weight: 600;
  line-height: 1.5;
  letter-spacing: -.02em;
}

.settings-sidebar nav {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.settings-sidebar button {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 39px;
  padding: 0 12px;
  border-radius: 8px;
  font-size: 13.5px;
  color: var(--sidebar-foreground);
  cursor: pointer;
}

.settings-sidebar button:hover { background: var(--workspace-hover); }
.settings-sidebar button:focus-visible { outline: 2px solid var(--ring); outline-offset: -2px; }
.settings-sidebar button[aria-current] {
  color: var(--foreground);
  background: var(--workspace-selected);
  font-weight: 500;
}

.settings-summary {
  margin: auto 9px 0;
  padding-top: 14px;
  display: grid;
  gap: 4px;
  font-size: 12px;
  line-height: 1.5;
  color: var(--muted-foreground);
  border-top: 1px solid var(--input);
  overflow-wrap: anywhere;
}

.settings-summary strong { color: var(--sidebar-foreground); font-weight: 500; font-size: 13px; }

.settings-page {
  min-width: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.settings-page > header, .settings-page > footer {
  display: flex;
  align-items: center;
  flex: none;
  gap: 8px;
}

.settings-page > header {
  justify-content: space-between;
  padding: 19px calc(var(--inset) - 8px) 0 var(--inset);
}

.settings-page > header h2 { font-size: 18px; font-weight: 600; letter-spacing: -.015em; }
.settings-body {
  flex: 1;
  min-height: 0;
  padding: 16px var(--inset) 18px;
  overflow: auto;
  overscroll-behavior: contain;
  scrollbar-width: thin;
}

.compact .settings-body { padding-top: 5px; }
.settings-page > footer {
  justify-content: flex-end;
  padding: 13px var(--inset);
  border-top: 1px solid var(--border);
}

.settings-page > footer button { font-size: 13px; border-radius: 9px; }
.settings-page[data-page="model"] .settings-body { padding-top: 5px; }
.connection-status {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  max-height: 4.5em;
  overflow-y: auto;
  margin-right: auto;
  font-size: 12px;
  line-height: 1.45;
  overflow-wrap: anywhere;
  color: var(--muted-foreground);
}
.connection-status svg { width: 15px; height: 15px; flex: none; }
.connection-status[data-kind="success"] { color: var(--workspace-success); }
.connection-status[data-kind="error"] { color: var(--destructive); }
@media (max-width: 500px) {
  .settings-page > footer { flex-wrap: wrap; }
  .connection-status { width: 100%; }
}

@media (max-width: 760px) {
  .settings-dialog, .settings-dialog.compact { --inset: 19px; --nav-width: 130px; }
  .settings-sidebar { padding-inline: 7px; }
  .settings-sidebar button { padding-inline: 10px; gap: 7px; }
}

@media (max-width: 610px) {
  .settings-dialog, .settings-dialog.compact {
    --inset: 14px;
    width: calc(100% - 16px);
    max-height: calc(100dvh - 16px);
    height: 720px;
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: auto minmax(0, 1fr);
  }
  .settings-dialog.compact { height: auto; }
  .settings-sidebar { padding: 8px; box-shadow: none; }
  .settings-sidebar nav { flex-direction: row; }
  .settings-sidebar .settings-label { position: absolute; clip-path: inset(50%); margin: 0; }
  .settings-summary, .settings-sidebar svg { display: none; }
  .settings-sidebar button {
    flex: 1;
    justify-content: center;
    font-size: 13px;
    white-space: nowrap;
    padding: 0;
  }
  .settings-sidebar button[data-section="model"] { flex: 1.7; }
  .settings-sidebar button[data-section="shortcuts"] { flex: 1.4; }
  .settings-page > header { padding-top: 9px; }
  .settings-page > header h2 { font-size: 16px; }
  .settings-body { flex: 1 1 auto; padding-block: 10px 15px; }
  .compact .settings-body { padding-top: 4px; }
  .settings-page > footer { padding-block: 9px; }
}

@media (max-width: 370px) {
  .settings-sidebar button { font-size: 12px; }
}

@media (pointer: coarse) {
  .settings-sidebar button, .settings-page > footer button { min-height: 44px; }
}
@media (prefers-reduced-motion: reduce) {
  .settings-dialog, [data-slot="dialog-overlay"]:has(+ .settings-dialog) { animation: none; }
}
</style>
