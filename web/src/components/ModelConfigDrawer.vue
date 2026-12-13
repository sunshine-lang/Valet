<script setup lang="ts">
import { ExternalLinkIcon, EyeIcon, EyeOffIcon, LoaderCircleIcon } from '@lucide/vue'
import { computed, onMounted, ref, watch } from 'vue'
import { toast } from 'vue-sonner'
import SettingRow from '@/components/SettingRow.vue'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Switch } from '@/components/ui/switch'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { api, ApiError } from '@/lib/api'
import type { AgentConfig, ProviderInfo } from '@/lib/types'

const INPUT_PRESETS = [
  { label: '32K', value: 32_768 },
  { label: '64K', value: 65_536 },
  { label: '128K', value: 131_072 },
  { label: '256K', value: 262_144 },
]
const OUTPUT_PRESETS = [
  { label: '8K', value: 8_192 },
  { label: '16K', value: 16_384 },
  { label: '32K', value: 32_768 },
  { label: '64K', value: 65_536 },
]

const props = defineProps<{ config: AgentConfig; saving: boolean }>()
const emit = defineEmits<{ save: [changes: Partial<AgentConfig> & { api_key: string }] }>()

const OTHER_MODEL = '__other__'

const loadFailed = ref(false)
const providers = ref<ProviderInfo[]>([])
const provider = ref('dashscope')
const apiBase = ref('')
const apiKey = ref('')
const showKey = ref(false)
const model = ref('')
const toolCalling = ref(true)
const imageInput = ref(false)
const customProtocol = ref(false)
const maxInput = ref<number | null>(null)
const maxOutput = ref<number | null>(null)
const inputText = ref('')
const outputText = ref('')
const testing = ref(false)

const currentProvider = computed(() => providers.value.find((item) => item.id === provider.value))
const modelChoice = computed(() => {
  const models = currentProvider.value?.models ?? []
  if (!models.length) return ''
  return models.some((item) => item.id === model.value) ? model.value : OTHER_MODEL
})
const hasSavedKey = computed(() => {
  const savedBase = props.config.api_base || currentProvider.value?.base_url || ''
  const nextBase = apiBase.value.trim() || currentProvider.value?.base_url || ''
  return props.config.api_key_set && props.config.provider === provider.value && savedBase === nextBase
})
const keyHint = computed(() => {
  if (hasSavedKey.value) return '留空时继续使用已保存的密钥。'
  const current = currentProvider.value
  if (current?.env_key_set) return `留空时使用环境变量 ${current.env_key} 中的密钥。`
  if (current?.env_key) return `也可以通过环境变量 ${current.env_key} 设置密钥。`
  return '填写供应商提供的密钥。'
})

const catalogModel = computed(() =>
  currentProvider.value?.models.find((item) => item.id === model.value),
)
const showAdvanced = computed(() => provider.value === 'custom' || !catalogModel.value)
const capabilityText = computed(() => {
  const item = catalogModel.value
  if (!item) return ''
  return [item.tools ? '支持工具调用' : '不支持工具调用', item.image ? '支持图片' : '仅文本'].join(' · ')
})

const checks = computed(() => [
  {
    key: 'tool',
    label: '工具调用',
    hint: '把文件、搜索等工具交给模型',
    get: () => toolCalling.value,
    set: (v: boolean) => (toolCalling.value = v),
  },
  {
    key: 'image',
    label: '图片输入',
    hint: '允许把图片发给模型',
    get: () => imageInput.value,
    set: (v: boolean) => (imageInput.value = v),
  },
  {
    key: 'proto',
    label: '自定义协议',
    hint: '不附加思考参数，适合不完全兼容 OpenAI 的接口',
    get: () => customProtocol.value,
    set: (v: boolean) => (customProtocol.value = v),
  },
])

function textFor(value: number | null, presets: { label: string; value: number }[]) {
  if (value == null) return ''
  return presets.find((item) => item.value === value)?.label ?? String(value)
}

function parseContext(raw: string, presets: { label: string; value: number }[]) {
  const text = raw.trim()
  if (!text) return null
  const preset = presets.find((item) => item.label.toLowerCase() === text.toLowerCase())
  if (preset) return preset.value
  const numeric = Number(text.replace(/[,\s_]/g, ''))
  if (!Number.isFinite(numeric) || numeric < 1) return null
  return Math.round(numeric)
}

function apply(config: AgentConfig) {
  provider.value = config.provider || 'dashscope'
  if (provider.value === 'custom' && !config.api_base) provider.value = 'dashscope'
  apiBase.value = config.api_base
  apiKey.value = ''
  showKey.value = false
  model.value = config.model
  toolCalling.value = config.tool_calling
  imageInput.value = config.image_input
  customProtocol.value = config.custom_protocol
  maxInput.value = config.max_input_tokens
  maxOutput.value = config.max_output_tokens
  inputText.value = textFor(config.max_input_tokens, INPUT_PRESETS)
  outputText.value = textFor(config.max_output_tokens, OUTPUT_PRESETS)
}

async function load() {
  loadFailed.value = false
  try {
    providers.value = await api.listProviders()
  } catch {
    loadFailed.value = true
  }
}

function onProvider(value: string) {
  const next = providers.value.find((item) => item.id === value)
  const previous = currentProvider.value
  if (!next) return
  const baseWasDefault = !apiBase.value || apiBase.value === previous?.base_url
  provider.value = value
  apiKey.value = ''
  showKey.value = false
  if (baseWasDefault) apiBase.value = next.base_url
  const ids = next.models.map((item) => item.id)
  if (ids[0] && !ids.includes(model.value)) model.value = ids[0]
}

function onModelChoice(value: string) {
  if (value === OTHER_MODEL) {
    if (currentProvider.value?.models.some((item) => item.id === model.value)) model.value = ''
    return
  }
  model.value = value
}

watch(() => props.config, apply, { immediate: true })
onMounted(load)

function pick(which: 'input' | 'output', preset: { label: string; value: number }) {
  if (which === 'input') {
    const same = maxInput.value === preset.value
    maxInput.value = same ? null : preset.value
    inputText.value = same ? '' : preset.label
  } else {
    const same = maxOutput.value === preset.value
    maxOutput.value = same ? null : preset.value
    outputText.value = same ? '' : preset.label
  }
}

function onInputText(raw: string) {
  inputText.value = raw
  maxInput.value = parseContext(raw, INPUT_PRESETS)
}

function onOutputText(raw: string) {
  outputText.value = raw
  maxOutput.value = parseContext(raw, OUTPUT_PRESETS)
}

const canSave = computed(() => providers.value.length > 0 && !!model.value.trim())
defineExpose({ canSave })

function save() {
  if (props.saving || !canSave.value) return
  emit('save', {
    provider: provider.value,
    api_base: apiBase.value.trim(),
    api_key: apiKey.value.trim(),
    model: model.value.trim(),
    tool_calling: toolCalling.value,
    image_input: imageInput.value,
    custom_protocol: customProtocol.value,
    max_input_tokens: maxInput.value,
    max_output_tokens: maxOutput.value,
  })
}

async function testConnection() {
  if (!model.value.trim()) {
    toast.error('请先填写模型名称')
    return
  }
  testing.value = true
  try {
    await api.testModel({
      provider: provider.value,
      api_base: apiBase.value.trim(),
      api_key: apiKey.value.trim(),
      model: model.value.trim(),
      thinking: props.config.thinking,
    })
    toast.success('连接成功')
  } catch (error) {
    toast.error(error instanceof ApiError ? error.message : '连接失败')
  } finally {
    testing.value = false
  }
}
</script>

<template>
  <div v-if="loadFailed" role="alert" class="flex items-center gap-3">
    <p class="text-sm text-destructive">模型配置加载失败</p>
    <Button variant="outline" @click="load">重试</Button>
  </div>
  <p v-else-if="!providers.length" role="status" class="text-sm text-muted-foreground">加载中…</p>
  <form v-else id="model-settings" class="min-w-0 space-y-6" @submit.prevent="save">
    <div class="flex items-center justify-between gap-2">
      <h2 class="text-sm font-medium">模型连接</h2>
      <a
        v-if="currentProvider?.docs_url"
        :href="currentProvider.docs_url"
        :aria-label="`查看${currentProvider.name}官方 API 文档`"
        target="_blank"
        rel="noopener noreferrer"
        class="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground hover:underline"
      >
        查看文档
        <ExternalLinkIcon class="size-3.5" aria-hidden="true" />
      </a>
    </div>
    <fieldset :disabled="saving" class="min-w-0 divide-y rounded-xl border">
      <SettingRow control="provider" label="供应商" hint="选择支持 OpenAI 兼容接口的供应商。">
        <Select :model-value="provider" :disabled="saving" @update:model-value="(value) => onProvider(String(value))">
          <SelectTrigger id="provider" class="w-full"><SelectValue placeholder="选择供应商" /></SelectTrigger>
          <SelectContent>
            <SelectItem v-for="item in providers" :key="item.id" :value="item.id">{{ item.name }}</SelectItem>
          </SelectContent>
        </Select>
      </SettingRow>
      <SettingRow
        control="api-base"
        label="接口地址"
        :hint="currentProvider?.base_url ? '留空时使用供应商的默认地址。' : '填写兼容 OpenAI 的接口地址。'"
      >
        <Input
          id="api-base"
          v-model="apiBase"
          :placeholder="currentProvider?.base_url || 'https://api.example.com/v1'"
          maxlength="500"
          autocomplete="off"
        />
      </SettingRow>
      <SettingRow control="api-key" label="API Key" :hint="keyHint">
        <div class="flex items-center gap-2">
          <div class="relative min-w-0 flex-1">
            <Input
              id="api-key"
              v-model="apiKey"
              :type="showKey ? 'text' : 'password'"
              class="pr-10"
              :placeholder="hasSavedKey || currentProvider?.env_key_set ? '选填' : '输入 API Key'"
              maxlength="500"
              autocomplete="off"
            />
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              class="absolute top-1/2 right-0.5 -translate-y-1/2 text-muted-foreground"
              :aria-label="showKey ? '隐藏 API Key' : '显示 API Key'"
              @click="showKey = !showKey"
            >
              <EyeOffIcon v-if="showKey" />
              <EyeIcon v-else />
            </Button>
          </div>
          <Button type="button" variant="outline" :disabled="testing" @click="testConnection">
            <LoaderCircleIcon v-if="testing" class="animate-spin" />
            测试连接
          </Button>
        </div>
      </SettingRow>
      <SettingRow :control="currentProvider?.models.length ? 'model-name' : 'model-id'" label="模型" :hint="capabilityText">
        <Select
          v-if="currentProvider?.models.length"
          :model-value="modelChoice"
          :disabled="saving"
          @update:model-value="(value) => onModelChoice(String(value))"
        >
          <SelectTrigger id="model-name" class="w-full"><SelectValue placeholder="选择模型" /></SelectTrigger>
          <SelectContent>
            <SelectItem v-for="item in currentProvider.models" :key="item.id" :value="item.id">{{ item.label }}</SelectItem>
            <SelectItem :value="OTHER_MODEL">其他模型…</SelectItem>
          </SelectContent>
        </Select>
        <Input
          v-if="!currentProvider?.models.length || modelChoice === OTHER_MODEL"
          id="model-id"
          v-model="model"
          aria-label="模型 ID"
          placeholder="输入模型 ID，例如 gpt-4.1"
          maxlength="128"
          autocomplete="off"
          required
        />
      </SettingRow>
    </fieldset>

    <template v-if="showAdvanced">
      <h2 class="text-sm font-medium">高级配置</h2>
      <fieldset :disabled="saving" class="min-w-0 divide-y rounded-xl border">
        <SettingRow v-for="item in checks" :key="item.key" :control="item.key" :label="item.label" :hint="item.hint">
          <div class="flex sm:justify-end">
            <Switch :id="item.key" :model-value="item.get()" @update:model-value="(value) => item.set(value === true)" />
          </div>
        </SettingRow>
        <SettingRow control="max-input" label="输入上限" hint="单次请求的最大输入 Token 数。">
          <Input
            id="max-input"
            :model-value="inputText"
            placeholder="使用供应商默认值"
            @update:model-value="(value) => onInputText(String(value))"
          />
          <div class="flex flex-wrap gap-1">
            <Button
              v-for="preset in INPUT_PRESETS"
              :key="preset.label"
              type="button"
              size="xs"
              :variant="maxInput === preset.value ? 'secondary' : 'ghost'"
              :aria-pressed="maxInput === preset.value"
              @click="pick('input', preset)"
            >
              {{ preset.label }}
            </Button>
          </div>
        </SettingRow>
        <SettingRow control="max-output" label="输出上限" hint="单次请求的最大输出 Token 数。">
          <Input
            id="max-output"
            :model-value="outputText"
            placeholder="使用供应商默认值"
            @update:model-value="(value) => onOutputText(String(value))"
          />
          <div class="flex flex-wrap gap-1">
            <Button
              v-for="preset in OUTPUT_PRESETS"
              :key="preset.label"
              type="button"
              size="xs"
              :variant="maxOutput === preset.value ? 'secondary' : 'ghost'"
              :aria-pressed="maxOutput === preset.value"
              @click="pick('output', preset)"
            >
              {{ preset.label }}
            </Button>
          </div>
        </SettingRow>
      </fieldset>
    </template>
  </form>
</template>
