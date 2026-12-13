<script setup lang="ts">
import {
  BoxIcon, ChevronDownIcon, CloudIcon, ExternalLinkIcon, EyeIcon, EyeOffIcon, KeyRoundIcon, TagIcon,
} from '@lucide/vue'
import { computed, nextTick, ref, watch } from 'vue'
import EffortSelector from '@/components/EffortSelector.vue'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Switch } from '@/components/ui/switch'
import { useConnectionTest } from '@/composables/useConnectionTest'
import { api, ApiError } from '@/lib/api'
import {
  changeBase, connectionParams, credentialSource, endpointHost, limitValue, modelChanges, modelDraft,
  normalizeBase, switchProvider,
} from '@/lib/modelConfig'
import type { AgentConfig, ProviderInfo } from '@/lib/types'
import { useAgentConfigStore } from '@/stores/agentConfig'
import { useSessionsStore } from '@/stores/sessions'

const props = defineProps<{ config: AgentConfig; providers: ProviderInfo[]; active: boolean }>()
const emit = defineEmits<{ saved: [config: AgentConfig] }>()
const settings = useAgentConfigStore()
const sessions = useSessionsStore()
const { testing, notice, invalidate, test } = useConnectionTest()

const capabilities = [
  { key: 'tool_calling', label: '工具调用', hint: '允许模型调用已启用的工具' },
  { key: 'image_input', label: '图片输入', hint: '允许在对话中添加图片' },
  { key: 'custom_protocol', label: '自定义协议', hint: '不向接口附加思考和并行工具参数' },
] as const
const limits = [
  { key: 'input', label: '输入上限', presets: ['32K', '64K', '128K', '256K'] },
  { key: 'output', label: '输出上限', presets: ['8K', '16K', '32K', '64K'] },
] as const

function initialDraft(config: AgentConfig) {
  const selected = props.providers.find(item => item.id === config.provider)!
  return modelDraft(config, selected)
}
const draft = ref(initialDraft(props.config))
const checkingHealth = ref(false)
const saving = computed(() => settings.saving || checkingHealth.value)
const showKey = ref(false)
const provider = computed(() => props.providers.find(item => item.id === draft.value.provider)!)
const catalog = computed(() => provider.value.models.find(item => item.id === draft.value.model.trim()))
const base = computed(() => normalizeBase(draft.value.api_base))
const host = computed(() => endpointHost(base.value))
const source = computed(() => credentialSource(props.config, provider.value, base.value, draft.value.api_key))
const customAddress = computed(() => base.value !== normalizeBase(provider.value.base_url))
const changedTarget = computed(() => draft.value.provider !== props.config.provider ||
  base.value !== normalizeBase(props.config.api_base || provider.value.base_url))
const keyLabel = computed(() => ({
  saved: '已保存', entered: '本次填写', environment: '环境变量', missing: '待填写',
})[source.value])
const keyHint = computed(() => {
  if (source.value === 'saved') return '留空可继续使用此地址已保存的密钥。'
  if (source.value === 'entered') return '保存后将使用新密钥。'
  if (customAddress.value || !provider.value.env_key) return '请单独填写此接口的密钥。'
  const name = provider.value.env_key
  return source.value === 'environment' ? `留空时使用 ${name}。` : `也可以在服务端设置 ${name}。`
})
const problem = computed(() => {
  if (!host.value) return '请填写完整的 HTTP 或 HTTPS 地址，不含凭据、查询参数或锚点。'
  if (source.value === 'missing') return `请填写 ${host.value} 对应的 API Key。`
  if (!draft.value.model.trim()) return '请填写模型 ID。'
  if (limits.some(item => limitValue(draft.value[item.key]) === undefined)) return '请输入 1 至 2,000,000 之间的整数，或使用 K 单位。'
  return ''
})
const hint = computed(() => {
  if (problem.value) return problem.value
  return changedTarget.value ? `保存将替换当前连接 · ${host.value}` : `测试将请求 ${host.value}`
})
const canSave = computed(() => !problem.value && !testing.value && !saving.value)

watch(draft, invalidate, { deep: true, flush: 'sync' })
watch(() => props.active, active => {
  if (!active) {
    invalidate()
    showKey.value = false
  }
})
watch(() => props.config, config => {
  draft.value = initialDraft(config)
  showKey.value = false
})

function onProvider(value: string) {
  const next = props.providers.find(item => item.id === value)
  if (!next || next.id === draft.value.provider) return
  draft.value = switchProvider(draft.value, props.config, next)
  showKey.value = false
}

function onBase(value: string) {
  changeBase(draft.value, value)
  if (!draft.value.api_key) showKey.value = false
}

function onModel(value: string) {
  const selected = provider.value.models.find(item => item.id === value)
  draft.value.manual = !selected
  draft.value.model = selected?.id ?? ''
  if (!selected) {
    draft.value.tool_calling = true
    draft.value.image_input = draft.value.custom_protocol = false
    nextTick(() => document.getElementById('model-id')?.focus())
  }
}

function testConnection() {
  if (!canSave.value) return
  const params = connectionParams(draft.value, provider.value)
  return test(signal => api.testModel(params, signal))
}

async function save() {
  if (!canSave.value) return
  invalidate()
  const changes = modelChanges(props.config, provider.value, draft.value)
  try {
    const saved = await settings.save(() => changes, props.config)
    if (saved) {
      // 首次设置后先让聊天输入框挂载，再关闭弹窗交还焦点。
      checkingHealth.value = true
      draft.value.api_key = ''
      await sessions.checkHealth()
      await nextTick()
      emit('saved', saved)
    }
  } catch (error) {
    notice.value = { kind: 'error', message: error instanceof ApiError && error.status < 500 ? error.message : '保存失败，请重试' }
  } finally {
    checkingHealth.value = false
  }
}

defineExpose({ canSave, testing, testConnection, notice, hint })
</script>

<template>
  <form id="model-settings" class="model-form" @submit.prevent="save">
    <p class="help">选择提供接口和密钥的平台。保存后，下一轮运行使用这组配置。</p>
    <fieldset :disabled="saving" class="grid min-w-0 gap-3">
      <div>
        <div class="field-title">
          <Label for="provider">供应商</Label><span>OpenAI Chat Completions</span>
        </div>
        <Select :model-value="draft.provider" :disabled="saving" @update:model-value="value => onProvider(String(value))">
          <SelectTrigger id="provider" class="w-full">
            <CloudIcon class="text-muted-foreground" />
            <SelectValue class="min-w-0 flex-1 truncate text-left" />
          </SelectTrigger>
          <SelectContent position="popper" :collision-padding="10" class="w-(--reka-select-trigger-width)">
            <SelectItem v-for="item in providers" :key="item.id" :value="item.id">
              {{ item.name }}{{ item.id === 'custom' ? ' · OpenAI 兼容' : '' }}
            </SelectItem>
          </SelectContent>
        </Select>
      </div>

      <div>
        <div class="field-title">
          <Label for="api-base">接口地址</Label>
          <button
            v-if="provider.base_url && customAddress" type="button" class="text-ring hover:underline"
            @click="onBase(provider.base_url)"
          >恢复默认地址</button>
          <span v-else>Base URL</span>
        </div>
        <Input
          id="api-base" :model-value="draft.api_base" placeholder="https://gateway.example/v1"
          maxlength="500" spellcheck="false" autocomplete="off" class="font-mono"
          :aria-invalid="!!draft.api_base && !host" @update:model-value="value => onBase(String(value))"
        />
      </div>

      <div>
        <div class="field-title">
          <Label for="api-key">API Key</Label>
          <span>{{ keyLabel }}</span>
        </div>
        <div class="relative">
          <KeyRoundIcon class="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            id="api-key" v-model="draft.api_key" :type="showKey ? 'text' : 'password'"
            :placeholder="source === 'saved' ? '使用已保存的密钥' : source === 'environment' ? '使用环境变量' : '输入 API Key'"
            maxlength="500" spellcheck="false" autocomplete="new-password" class="px-9" aria-describedby="key-hint"
          />
          <Button
            v-if="draft.api_key" type="button" variant="ghost" size="icon-sm"
            class="absolute top-1/2 right-1 -translate-y-1/2 text-muted-foreground"
            :aria-label="showKey ? '隐藏 API Key' : '显示 API Key'" @click="showKey = !showKey"
          >
            <EyeOffIcon v-if="showKey" /><EyeIcon v-else />
          </Button>
        </div>
        <div id="key-hint" class="help mt-1 flex flex-wrap items-center justify-between gap-x-2">
          <span>{{ keyHint }}</span>
          <a v-if="provider.docs_url" :href="provider.docs_url" target="_blank" rel="noopener noreferrer"
            class="inline-flex items-center gap-1 hover:text-foreground hover:underline"
          >查看文档<ExternalLinkIcon class="size-3" /></a>
        </div>
      </div>

      <div>
        <div class="field-title">
          <Label :for="provider.models.length ? 'model-name' : 'model-id'">{{ provider.models.length ? '默认模型' : '模型 ID' }}</Label>
          <span>全局默认</span>
        </div>
        <Select
          v-if="provider.models.length" :model-value="draft.manual ? '__other__' : draft.model"
          :disabled="saving" @update:model-value="value => onModel(String(value))"
        >
          <SelectTrigger id="model-name" class="w-full">
            <BoxIcon class="text-muted-foreground" />
            <SelectValue class="min-w-0 flex-1 truncate text-left" />
          </SelectTrigger>
          <SelectContent position="popper" :collision-padding="10" class="w-(--reka-select-trigger-width)">
            <SelectItem v-for="item in provider.models" :key="item.id" :value="item.id">{{ item.label }}</SelectItem>
            <SelectItem value="__other__">其他模型…</SelectItem>
          </SelectContent>
        </Select>
        <Input
          v-if="draft.manual" id="model-id" v-model="draft.model" aria-label="模型 ID" placeholder="填写供应商提供的模型 ID"
          maxlength="128" spellcheck="false" autocomplete="off" class="font-mono" :class="provider.models.length > 0 && 'mt-2'"
        />
        <p v-if="catalog" class="help mt-1 flex items-center gap-1.5">
          <TagIcon class="size-3.5 shrink-0" />{{ catalog.id }} · {{ catalog.tools ? '工具调用' : '不支持工具调用' }}{{ catalog.image ? ' · 图片输入' : '' }}
        </p>
      </div>

      <EffortSelector v-model="draft.thinking_effort" label="思考强度" />
      <details :key="draft.provider" class="text-[13px]">
        <summary class="flex cursor-pointer list-none items-center gap-1 font-medium text-muted-foreground hover:text-foreground">
          高级设置<ChevronDownIcon class="size-3.5" />
        </summary>
        <div v-if="!catalog" class="mt-2 divide-y rounded-xl border px-3">
          <div v-for="item in capabilities" :key="item.key" class="flex items-center justify-between gap-2 py-2.5">
            <div>
              <Label :for="item.key" class="text-[13px]">{{ item.label }}</Label>
              <p class="help mt-1">{{ item.hint }}</p>
            </div>
            <Switch :id="item.key" v-model="draft[item.key]" :disabled="saving" />
          </div>
        </div>
        <div class="mt-3 grid gap-3 @min-[510px]:grid-cols-2">
          <div v-for="item in limits" :key="item.key" class="grid min-w-0 gap-2">
            <Label :for="'max-' + item.key" class="text-[13px]">{{ item.label }}（Token）</Label>
            <Input
              :id="'max-' + item.key" v-model="draft[item.key]" placeholder="使用供应商默认值"
              :aria-invalid="limitValue(draft[item.key]) === undefined" autocomplete="off"
            />
            <div class="flex flex-wrap gap-1">
              <Button
                v-for="preset in item.presets" :key="preset" type="button" size="xs"
                :variant="limitValue(draft[item.key]) === limitValue(preset) ? 'secondary' : 'outline'"
                :aria-pressed="limitValue(draft[item.key]) === limitValue(preset)"
                @click="draft[item.key] = limitValue(draft[item.key]) === limitValue(preset) ? '' : preset"
              >{{ preset }}</Button>
            </div>
          </div>
        </div>
      </details>
    </fieldset>
  </form>
</template>

<style scoped>
.model-form { display: grid; gap: 13px; }
.model-form fieldset > div { min-width: 0; }
.field-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  font-size: 11.5px;
  line-height: 18px;
  color: var(--muted-foreground);
  margin-bottom: 6px;
}
.field-title label { font-size: 13px; color: var(--foreground); }
.help { font-size: 12px; line-height: 18px; overflow-wrap: anywhere; color: var(--muted-foreground); }
.model-form :deep(:is([data-slot="input"], [data-slot="select-trigger"])) {
  border-radius: 9px;
  box-shadow: none;
  font-size: 13px;
}
.model-form :deep([data-slot="select-trigger"]) { gap: 9px; }
.model-form :deep([data-slot="select-value"]) { display: block; }
details[open] > summary svg { transform: rotate(180deg); }
@media (pointer: coarse) {
  .model-form :deep([data-slot="input"]) { font-size: 16px; }
  .model-form :deep(:is([data-slot="input"], [data-slot="select-trigger"])) { min-height: 44px; }
}
</style>
