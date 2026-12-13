import { defineStore } from 'pinia'
import { ref } from 'vue'
import { api } from '@/lib/api'
import type { ChatSession } from '@/lib/types'

export const useSessionsStore = defineStore('sessions', () => {
  const sessions = ref<ChatSession[]>([])
  const agentName = ref('Valet')
  const llmConfigured = ref<boolean | null>(null)
  const modelSetupMessage = ref<string | null>(null)
  const backendOnline = ref<boolean | null>(null)
  // 列表和健康检查并行请求，列表失败不代表聊天服务离线。
  const listFailed = ref(false)
  let listRequest = 0
  let healthRequest: Promise<void> | null = null

  async function refresh(created?: ChatSession) {
    const request = ++listRequest
    // 创建成功到列表刷新之间仍能返回该会话，列表请求失败也不会失去入口。
    if (created && !sessions.value.some(row => row.id === created.id)) sessions.value.unshift(created)
    try {
      const rows = await api.listSessions()
      if (request !== listRequest) return
      sessions.value = rows
      listFailed.value = false
    } catch {
      if (request === listRequest) listFailed.value = true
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
    agentName,
    llmConfigured,
    modelSetupMessage,
    backendOnline,
    listFailed,
    refresh,
    checkHealth,
    remove,
  }
})
