import { defineStore } from 'pinia'
import { ref } from 'vue'
import { api } from '@/lib/api'
import type { ChatSession, Usage } from '@/lib/types'

export const useSessionsStore = defineStore('sessions', () => {
  const sessions = ref<ChatSession[]>([])
  const usage = ref<Usage | null>(null)
  const agentName = ref('Valet')
  const llmConfigured = ref<boolean | null>(null)
  const modelSetupMessage = ref<string | null>(null)
  const backendOnline = ref<boolean | null>(null)
  // 列表和健康检查并行请求，列表失败不代表聊天服务离线。
  const listFailed = ref(false)
  let listRequest = 0
  let healthRequest: Promise<void> | null = null

  async function refresh() {
    const request = ++listRequest
    try {
      const rows = await api.listSessions()
      if (request !== listRequest) return
      sessions.value = rows
      listFailed.value = false
    } catch {
      if (request === listRequest) listFailed.value = true
    }
  }

  async function refreshUsage() {
    try {
      usage.value = await api.usageToday()
    } catch {
      usage.value = null
    }
  }

  function checkHealth() {
    // 应用框架和对话页同时挂载时，共享同一次检查。
    healthRequest ??= loadHealth().finally(() => { healthRequest = null })
    return healthRequest
  }

  async function loadHealth() {
    try {
      const h = await api.health()
      llmConfigured.value = h.llm_configured
      modelSetupMessage.value = h.setup_message
      backendOnline.value = true
      if (h.name) {
        agentName.value = h.name
        document.title = h.name
      }
    } catch {
      backendOnline.value = false
    }
  }

  async function remove(id: string) {
    await api.deleteSession(id)
    listRequest++
    sessions.value = sessions.value.filter((s) => s.id !== id)
  }

  return {
    sessions,
    usage,
    agentName,
    llmConfigured,
    modelSetupMessage,
    backendOnline,
    listFailed,
    refresh,
    refreshUsage,
    checkHealth,
    remove,
  }
})
