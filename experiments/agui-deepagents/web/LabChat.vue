<script setup>
import { ref } from 'vue'
import { CopilotChat, useInterrupt } from '@copilotkit/vue/v2'

const { slotProps, resolve } = useInterrupt({ agentId: 'lab', renderInChat: false })
const busy = ref(false)
const error = ref('')
async function decide(interrupt, requests, type) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await resolve({ decisions: requests.map(() => ({ type })) }, interrupt.id)
  } catch (cause) {
    error.value = cause.message || '提交失败，请检查后端日志。'
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <main>
    <header><h1>Agent 实验</h1><p>试试「把明天检查构建写到 notes/plan.txt」。写入前会请你确认。</p></header>
    <section v-for="item in slotProps?.interrupts ?? []" :key="item.id" class="approval" aria-label="工具审批">
      <strong>确认以下操作？</strong>
      <div v-for="(action, index) in item.metadata.langgraph.raw.action_requests" :key="index">
        <code>{{ action.name }}</code> {{ action.args.text }}
      </div>
      <button :disabled="busy" @click="decide(item, item.metadata.langgraph.raw.action_requests, 'approve')">批准</button>
      <button :disabled="busy" @click="decide(item, item.metadata.langgraph.raw.action_requests, 'reject')">拒绝</button>
    </section>
    <p v-if="error" role="alert">{{ error }}</p>
    <div class="chat"><CopilotChat agent-id="lab" /></div>
  </main>
</template>
<style scoped>
main { max-width: 56rem; height: 100dvh; margin: auto; display: flex; flex-direction: column; font-family: system-ui, sans-serif; }
header, .approval { padding: 1rem 1.25rem; border-bottom: 1px solid #ddd; }
h1 { margin: 0; font-size: 1.25rem; }
p { margin: .5rem 0 0; }
.chat { flex: 1; min-height: 0; }
button { margin: .6rem .5rem 0 0; border: 1px solid #999; padding: .3rem .9rem; border-radius: .35rem; cursor: pointer; }
</style>
