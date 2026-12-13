<script setup lang="ts">
import { CheckIcon, LoaderCircleIcon } from '@lucide/vue'
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { toast } from 'vue-sonner'
import ManagementPage from '@/components/ManagementPage.vue'
import ModelConfigDrawer from '@/components/ModelConfigDrawer.vue'
import SettingRow from '@/components/SettingRow.vue'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Textarea } from '@/components/ui/textarea'
import { useTheme } from '@/composables/useTheme'
import { api, ApiError } from '@/lib/api'
import type { AgentConfig } from '@/lib/types'
import { useSessionsStore } from '@/stores/sessions'
import RunDetailView from '@/views/RunDetailView.vue'
import RunsView from '@/views/RunsView.vue'
import ToolsView from '@/views/ToolsView.vue'

const sections = [
  { id: 'general', label: '通用' },
  { id: 'appearance', label: '外观' },
  { id: 'model', label: '模型' },
  { id: 'tools', label: '工具' },
] as const

const route = useRoute()
const router = useRouter()
const sessions = useSessionsStore()
const { isDark, toggle } = useTheme()
const isRuns = computed(() => route.params.section === 'runs' || route.name === 'settings-run')
const section = computed(() => sections.find((item) => item.id === route.params.section)?.id ?? 'general')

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

const config = ref<AgentConfig | null>(null)
const general = ref<ReturnType<typeof generalFields> | null>(null)
const modelForm = ref<InstanceType<typeof ModelConfigDrawer> | null>(null)
const loadFailed = ref(false)
const saving = ref(false)

async function load() {
  loadFailed.value = false
  try {
    const result = await api.getAgentConfig()
    config.value = result.config
    general.value = generalFields(result.config)
  } catch {
    loadFailed.value = true
  }
}

watch(isRuns, (runs) => {
  if (!runs && !config.value) load()
}, { immediate: true })

async function save(changes: Partial<AgentConfig> & { api_key?: string }) {
  if (saving.value) return
  saving.value = true
  try {
    // PUT 替换完整配置，只将本页编辑的字段合入最新配置。
    const latest = await api.getAgentConfig()
    const result = await api.updateAgentConfig({ ...latest.config, ...changes })
    config.value = result.config
    if ('model' in changes) {
      await sessions.checkHealth()
      if (sessions.llmConfigured) toast.success('模型配置已保存，可以开始对话')
      else toast.message('模型选项已保存，请继续填写 API Key')
    } else if ('system_prompt' in changes) {
      general.value = generalFields(result.config)
      toast.success('通用设置已保存')
    }
  } catch (error) {
    toast.error(error instanceof ApiError ? error.message : '保存失败')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <RunDetailView v-if="isRuns && route.params.id" />
  <RunsView v-else-if="isRuns" />
  <ManagementPage v-else title="设置">
    <template #actions>
      <Button
        v-if="section === 'general' || section === 'model'"
        type="submit"
        :form="`${section}-settings`"
        :disabled="saving || !config || (section === 'model' && !modelForm?.canSave)"
      >
        <LoaderCircleIcon v-if="saving" class="animate-spin" />
        <CheckIcon v-else />
        保存
      </Button>
    </template>

    <Tabs :model-value="section" class="min-w-0 gap-6" @update:model-value="(id) => router.push(`/settings/${id}`)">
      <TabsList class="w-60 max-w-full" aria-label="设置分类">
        <TabsTrigger v-for="item in sections" :key="item.id" :value="item.id">{{ item.label }}</TabsTrigger>
      </TabsList>

      <TabsContent value="appearance">
        <h2 class="mb-6 text-sm font-medium">界面主题</h2>
        <div class="rounded-xl border">
          <SettingRow control="dark-mode" label="深色模式" hint="关闭后使用浅色界面。">
            <div class="flex sm:justify-end">
              <Switch id="dark-mode" :model-value="isDark" @update:model-value="toggle" />
            </div>
          </SettingRow>
        </div>
      </TabsContent>

      <div v-if="section !== 'appearance' && loadFailed" role="alert" class="flex items-center gap-3">
        <p class="text-sm text-destructive">设置加载失败</p>
        <Button variant="outline" @click="load">重试</Button>
      </div>
      <p v-else-if="section !== 'appearance' && !config" role="status" class="text-sm text-muted-foreground">加载中…</p>
      <template v-else-if="config">
        <TabsContent value="general">
          <form v-if="general" id="general-settings" @submit.prevent="save(general)">
            <h2 class="mb-6 text-sm font-medium">运行参数</h2>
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
              <div class="space-y-3 p-4 sm:p-6">
                <Label for="system-prompt">系统提示词</Label>
                <Textarea id="system-prompt" v-model="general.system_prompt" rows="8" maxlength="8000" class="max-h-96 min-h-40 leading-6" />
              </div>
            </fieldset>
          </form>
        </TabsContent>
        <TabsContent value="model" class="min-w-0">
          <ModelConfigDrawer ref="modelForm" :config="config" :saving="saving" @save="save" />
        </TabsContent>
        <TabsContent value="tools" class="min-w-0">
          <ToolsView :enabled="config.enabled_tools" :saving="saving" @change="(tools) => save({ enabled_tools: tools })" />
        </TabsContent>
      </template>
    </Tabs>
  </ManagementPage>
</template>
