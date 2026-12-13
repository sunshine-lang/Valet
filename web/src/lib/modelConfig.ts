import type { AgentConfig, ProviderInfo } from './types'

export type Effort = AgentConfig['thinking_effort']
export const efforts = [
  { id: 'off', label: '关闭' },
  { id: 'low', label: '低' },
  { id: 'medium', label: '中' },
  { id: 'high', label: '高' },
  { id: 'max', label: '极高' },
] as const

export function effortLabel(value?: string) {
  return efforts.find(item => item.id === value)?.label ?? '未知'
}

export function modelOptions(provider: ProviderInfo | undefined, current: string) {
  const choices = provider?.models.map(({ id, label }) => ({ id, label })) ?? []
  if (current && !choices.some(item => item.id === current)) choices.unshift({ id: current, label: current })
  return choices
}

// 与服务端 normalize_api_base 保持一致，不把不同路径的网关视作同一目标。
export function normalizeBase(value: string) {
  return value.trim().replace(/\/+$/, '').replace(/\/chat\/completions$/, '').replace(/\/+$/, '')
}

export function endpointHost(value: string) {
  if (!/^https?:\/\/[^/]/i.test(value) || /[\\\s?#@]/.test(value) || /^https?:\/\/[^/]*:(?:\/|$)/i.test(value)) return ''
  try {
    const url = new URL(value)
    return url.port === '0' ? '' : url.host
  } catch {
    return ''
  }
}

export function credentialSource(
  saved: AgentConfig, provider: ProviderInfo, base: string, entered: string,
) {
  if (!endpointHost(base)) return 'missing'
  if (entered.trim()) return 'entered'
  const defaultBase = normalizeBase(provider.base_url)
  if (saved.api_key_set && saved.provider === provider.id && (normalizeBase(saved.api_base) || defaultBase) === base) {
    return 'saved'
  }
  return provider.env_key_set && defaultBase === base ? 'environment' : 'missing'
}

export function limitValue(text: string) {
  const raw = text.trim()
  if (!raw) return null
  if (!/^\d+k?$/i.test(raw)) return undefined
  const value = parseInt(raw, 10) * (/k$/i.test(raw) ? 1024 : 1)
  return value >= 1 && value <= 2_000_000 ? value : undefined
}

function limitLabel(value: number | null) {
  if (!value) return ''
  return value % 1024 === 0 ? (value / 1024) + 'K' : String(value)
}

export function modelDraft(saved: AgentConfig, provider: ProviderInfo) {
  const original = saved.provider === provider.id
  const model = original ? saved.model : provider.models[0]?.id ?? ''
  return {
    provider: provider.id,
    api_base: (original && saved.api_base) || provider.base_url,
    api_key: '',
    model,
    manual: !provider.models.some(item => item.id === model),
    thinking_effort: saved.thinking_effort,
    tool_calling: original ? saved.tool_calling : true,
    image_input: original && saved.image_input,
    custom_protocol: original && saved.custom_protocol,
    input: limitLabel(saved.max_input_tokens),
    output: limitLabel(saved.max_output_tokens),
  }
}

export type ModelDraft = ReturnType<typeof modelDraft>

export function switchProvider(draft: ModelDraft, saved: AgentConfig, provider: ProviderInfo) {
  // 服务地址、临时凭证和模型选择归供应商，思考强度和上下文上限是全局偏好。
  return {
    ...modelDraft(saved, provider),
    thinking_effort: draft.thinking_effort,
    input: draft.input,
    output: draft.output,
  }
}

export function changeBase(draft: ModelDraft, value: string) {
  if (normalizeBase(value) !== normalizeBase(draft.api_base)) draft.api_key = ''
  draft.api_base = value
}

export function connectionParams(draft: ModelDraft, provider: ProviderInfo) {
  const model = draft.model.trim()
  const catalog = provider.models.find(item => item.id === model)
  return {
    provider: provider.id,
    model,
    api_base: normalizeBase(draft.api_base),
    api_key: draft.api_key.trim(),
    thinking_effort: draft.thinking_effort,
    thinking: draft.thinking_effort !== 'off',
    custom_protocol: !catalog && draft.custom_protocol,
  }
}

export function changedFields<T extends object>(before: T, after: T) {
  const diff: Partial<T> = {}
  for (const key of Object.keys(after) as (keyof T)[]) {
    if (before[key] !== after[key]) diff[key] = after[key]
  }
  return diff
}

export function modelChanges(saved: AgentConfig, provider: ProviderInfo, draft: ModelDraft) {
  const { api_key, ...params } = connectionParams(draft, provider)
  const catalog = provider.models.find(item => item.id === params.model)
  // 未指定过地址的旧配置继续使用区域默认值，避免只调思考强度也改写地址。
  if (!api_key && saved.provider === provider.id && !saved.api_base && params.api_base === normalizeBase(provider.base_url)) {
    params.api_base = ''
  }
  const fields = {
    ...params,
    image_input: catalog?.image ?? draft.image_input,
    tool_calling: catalog?.tools ?? draft.tool_calling,
    max_input_tokens: limitValue(draft.input),
    max_output_tokens: limitValue(draft.output),
  }
  if (fields.max_input_tokens === undefined || fields.max_output_tokens === undefined) {
    throw new Error('无效的输入或输出上限')
  }
  const changes = changedFields<Partial<AgentConfig>>(saved, fields)
  return api_key ? { ...changes, api_key } : changes
}
