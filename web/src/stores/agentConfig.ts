import { defineStore } from 'pinia'
import { ref } from 'vue'
import { api, ApiError } from '@/lib/api'
import type { AgentConfig, ProviderInfo } from '@/lib/types'

type ConfigChanges = Partial<AgentConfig> & { api_key?: string }
type ConfigPatch = ConfigChanges | ((latest: AgentConfig) => ConfigChanges)

// 设置弹窗和常驻的输入框共用已生效的配置。表单草稿（尤其是临时密钥）只在弹窗内保存。
export const useAgentConfigStore = defineStore('agentConfig', () => {
  const config = ref<AgentConfig | null>(null)
  const providers = ref<ProviderInfo[]>([])
  const saving = ref(false)
  let reading: Promise<AgentConfig> | undefined
  let writing: Promise<AgentConfig> | undefined
  let catalog: Promise<void> | undefined

  function load(): Promise<AgentConfig> {
    // 关闭后立即重开设置时，等待刚才的保存结果，避免用旧值初始化新表单。
    if (writing) return writing.catch(() => load())
    if (reading) return reading
    const request = api.getAgentConfig().then(result => {
      // 保存成功后作废仍在途的旧读取。
      if (reading === request) config.value = result.config
      return config.value ?? result.config
    }).finally(() => {
      if (reading === request) reading = undefined
    })
    reading = request
    return request
  }

  function loadProviders() {
    catalog ??= api.listProviders().then(rows => {
      providers.value = rows
    }).finally(() => { catalog = undefined })
    return catalog
  }

  function save(changes: ConfigPatch, expectedConnection?: AgentConfig) {
    if (writing) return
    saving.value = true
    // PUT 是全量替换，先读取最新配置，再合入当前操作的字段。
    writing = api.getAgentConfig()
      .then(({ config: latest }) => {
        // 不能把为旧连接输入的密钥或模型选择合入另一条连接。
        if (expectedConnection && (expectedConnection.provider !== latest.provider ||
            expectedConnection.api_base !== latest.api_base || expectedConnection.model !== latest.model)) {
          throw new ApiError(409, '连接已在其他页面更改，请重新打开模型服务后确认')
        }
        const patch = typeof changes === 'function' ? changes(latest) : changes
        return api.updateAgentConfig({ ...latest, ...patch })
      })
      .then(result => {
        reading = undefined
        config.value = result.config
        return result.config
      })
      .finally(() => {
        writing = undefined
        saving.value = false
      })
    return writing
  }

  function setTool(name: string, enabled: boolean) {
    return save(latest => {
      const tools = new Set(latest.enabled_tools)
      if (enabled) tools.add(name)
      else tools.delete(name)
      return { enabled_tools: [...tools] }
    })
  }

  return { config, providers, saving, load, loadProviders, save, setTool }
})
