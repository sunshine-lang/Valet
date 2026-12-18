<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { api, type ChatMessage, type ChatSession } from './lib/api'

const sessions = ref<ChatSession[]>([])
const currentId = ref<string | null>(null)
const messages = ref<ChatMessage[]>([])
const draft = ref('')
const busy = ref(false)
const error = ref('')

async function refreshSessions() {
  sessions.value = await api.listSessions()
}

async function openSession(id: string) {
  currentId.value = id
  error.value = ''
  const detail = await api.getSession(id)
  messages.value = detail.messages
}

async function newSession() {
  const created = await api.createSession()
  await refreshSessions()
  await openSession(created.id)
}

async function removeSession(id: string) {
  await api.deleteSession(id)
  if (currentId.value === id) {
    currentId.value = null
    messages.value = []
  }
  await refreshSessions()
}

async function send() {
  const content = draft.value.trim()
  if (!content || !currentId.value || busy.value) return
  busy.value = true
  error.value = ''
  messages.value.push({ id: `local-${Date.now()}`, role: 'user', content })
  draft.value = ''
  try {
    const result = await api.sendMessage(currentId.value!, content)
    messages.value.push(...result.messages)
    await refreshSessions()
  } catch (e) {
    error.value = e instanceof Error ? e.message : '发送失败'
  } finally {
    busy.value = false
  }
}

onMounted(async () => {
  try {
    await refreshSessions()
    if (sessions.value.length) await openSession(sessions.value[0].id)
    else await newSession()
  } catch (e) {
    error.value = e instanceof Error ? e.message : '后端未启动'
  }
})
</script>

<template>
  <div class="app">
    <aside>
      <header>Valet MVP</header>
      <button class="new" @click="newSession">＋ 新对话</button>
      <ul>
        <li v-for="s in sessions" :key="s.id" :class="{ active: s.id === currentId }">
          <span @click="openSession(s.id)">{{ s.title }}</span>
          <button class="del" title="删除" @click="removeSession(s.id)">×</button>
        </li>
      </ul>
    </aside>

    <main>
      <div class="log">
        <div v-for="m in messages" :key="m.id" :class="['bubble', m.role]">
          <span class="tag">{{ m.role }}</span>
          <pre>{{ m.content }}</pre>
        </div>
        <p v-if="!messages.length" class="empty">还没有消息，问点什么吧。</p>
        <p v-if="busy" class="empty">思考中…</p>
      </div>
      <p v-if="error" class="error">{{ error }}</p>
      <form @submit.prevent="send">
        <input v-model="draft" placeholder="输入消息，回车发送" :disabled="busy" />
        <button type="submit" :disabled="busy || !draft.trim()">发送</button>
      </form>
    </main>
  </div>
</template>
