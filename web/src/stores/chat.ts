import { acceptHMRUpdate, defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { toast } from 'vue-sonner'
import { api, ApiError } from '@/lib/api'
import * as direct from '@/lib/agui'
import type { Message, MessageFeedback, PendingConfirmation, Run, Step, StreamEvent } from '@/lib/types'
import { useSessionsStore } from './sessions'

export const useChatStore = defineStore('chat', () => {
  const sessionId = ref<string | null>(null)
  const messages = ref<Message[]>([])
  const runs = ref<Run[]>([])
  const toolStepsByRun = ref<Record<string, Step[]>>({})
  const pending = ref<PendingConfirmation | null>(null)
  const draft = ref<{ runId: string; text: string } | null>(null)
  const thinking = ref<{ runId: string; text: string } | null>(null)
  const activeRunId = ref<string | null>(null)
  const loading = ref(false)
  const permissionMode = ref<'ask' | 'assist' | 'full'>('assist')
  const workspace = ref('')
  const plan = ref<{ userId: string; text: string; skills: string[]; mentions: string[]; steps: string } | null>(null)

  const sessionsStore = useSessionsStore()

  const busy = computed(() => activeRunId.value !== null)
  const runsById = computed(() => Object.fromEntries(runs.value.map((r) => [r.id, r])))

  let reviews: direct.DirectDetail['reviews'] = []
  let choices: string[] = []
  let refreshTimer: ReturnType<typeof setTimeout> | undefined

  function retryRestore(id: string, delay: number) {
    clearTimeout(refreshTimer)
    refreshTimer = setTimeout(async () => {
      if (sessionId.value !== id) return
      try {
        await restoreDirect(id)
        if (!sessionsStore.backendOnline || !sessionsStore.llmConfigured) await sessionsStore.checkHealth()
      } catch (error) { recoverRead(id, error) }
    }, delay)
  }

  function recoverRead(id: string, error: unknown) {
    if (sessionId.value !== id) return
    if (error instanceof TypeError || (error instanceof direct.AgentRequestError && error.status >= 500)) {
      retryRestore(id, 1500)
    } else showError(error)
  }

  async function restoreDirect(id: string) {
    const detail = await direct.loadThread(id)
    if (sessionId.value !== id) return
    clearTimeout(refreshTimer)
    messages.value = detail.messages
    runs.value = detail.runs
    const byRun: Record<string, Step[]> = {}
    for (const step of detail.steps) {
      const steps = (byRun[step.run_id] ??= [])
      steps.push(step)
    }
    toolStepsByRun.value = byRun
    const latest = runs.value.at(-1)
    reviews = detail.reviews
    choices = []
    workspace.value = detail.session.workspace || ''
    pending.value = latest ? direct.approval(reviews, latest.id, choices) : null
    activeRunId.value = latest?.status === 'running' ? latest.id : null
    if (activeRunId.value) {
      // A refreshed browser can reattach while the server is still finishing a turn.
      retryRestore(id, 700)
    }
  }

  function showError(error: unknown) {
    toast.error(error instanceof Error ? error.message : '连接中断，请稍后重试')
  }

  async function runDirect(id: string, run: Run, input: Message | null, planSteps: string[] = []) {
    clearTimeout(refreshTimer)
    const resume = input ? undefined : direct.decisions(reviews, choices)
    activeRunId.value = run.id
    pending.value = null
    try {
      const receive = handlerFor(id)
      await direct.execute(id, run, input, resume,
        step => receive({ event: 'step.updated', data: step }),
        text => receive({ event: 'message.delta', data: { run_id: run.id, text } }),
        workspace.value,
        planSteps,
      )
    } catch (error) {
      showError(error)
    } finally {
      if (sessionId.value === id) {
        draft.value = null
        activeRunId.value = null
        try { await restoreDirect(id) } catch (error) { recoverRead(id, error) }
      }
      void sessionsStore.refresh()
    }
  }

  function reset() {
    clearTimeout(refreshTimer)
    reviews = []
    choices = []
    sessionId.value = null
    messages.value = []
    runs.value = []
    toolStepsByRun.value = {}
    pending.value = null
    draft.value = null
    thinking.value = null
    activeRunId.value = null
    permissionMode.value = 'assist'
    workspace.value = ''
    plan.value = null
  }

  async function open(id: string) {
    if (sessionId.value === id && !loading.value) return
    reset()
    sessionId.value = id
    loading.value = true
    try {
      if (direct.directThread(id)) {
        try { await restoreDirect(id) } catch (error) { recoverRead(id, error) }
        return
      }
      const detail = await api.getSession(id)
      if (sessionId.value !== id) return
      messages.value = detail.messages
      runs.value = detail.runs
      pending.value = detail.pending_confirmation
      permissionMode.value = detail.session.permission_mode || 'assist'
    } finally {
      loading.value = false
    }
  }

  async function ensureSession(): Promise<string> {
    if (sessionId.value) return sessionId.value
    const session = await api.createSession()
    sessionId.value = session.id
    return session.id
  }

  function upsertRun(run: Run) {
    const i = runs.value.findIndex((r) => r.id === run.id)
    if (i >= 0) runs.value[i] = { ...runs.value[i], ...run }
    else runs.value.push(run)
  }

  function upsertToolStep(step: Step) {
    if (step.type !== 'tool_call' || !step.attributes.agui) return
    const steps = (toolStepsByRun.value[step.run_id] ??= [])
    const index = steps.findIndex(item => item.id === step.id)
    if (index >= 0) steps[index] = step
    else {
      steps.push(step)
      steps.sort((a, b) => a.seq - b.seq)
    }
  }

  function handle(e: StreamEvent) {
    switch (e.event) {
      case 'run.started':
        upsertRun(e.data.run)
        if (!messages.value.some((item) => item.id === e.data.user_message.id)) messages.value.push(e.data.user_message)
        activeRunId.value = e.data.run.id
        pending.value = null
        if (e.data.user_message.seq === 1) sessionsStore.refresh()
        break
      case 'run.resumed':
        upsertRun(e.data.run)
        activeRunId.value = e.data.run.id
        pending.value = null
        break
      case 'message.delta':
        if (draft.value?.runId === e.data.run_id) draft.value.text += e.data.text
        else draft.value = { runId: e.data.run_id, text: e.data.text }
        break
      case 'message.thinking':
        if (thinking.value?.runId === e.data.run_id) thinking.value.text += e.data.text
        else thinking.value = { runId: e.data.run_id, text: e.data.text }
        break
      case 'message.completed':
        if (messages.value.some((m) => m.id === e.data.id)) break
        messages.value.push(e.data)
        if (e.data.role === 'assistant') {
          draft.value = null
          thinking.value = null
        }
        break
      case 'step.updated':
      case 'step.started':
      case 'step.completed':
        upsertToolStep(e.data)
        break
      case 'confirmation.required':
        pending.value = e.data
        break
      case 'run.finished':
        upsertRun(e.data)
        activeRunId.value = null
        draft.value = null
        break
    }
  }

  async function consume(sid: string, stream: Promise<void>) {
    try {
      await stream
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : '连接中断，请稍后重试')
    } finally {
      if (sessionId.value === sid) {
        if (activeRunId.value) {
          // 流意外断开：以服务端状态为准重新加载
          sessionId.value = null
          await open(sid)
        }
        activeRunId.value = null
        draft.value = null
        thinking.value = null
      }
      sessionsStore.refresh()
      sessionsStore.refreshUsage()
    }
  }

  function handlerFor(sid: string) {
    return (e: StreamEvent) => {
      if (sessionId.value === sid) handle(e)
    }
  }

  async function fileToAttachment(file: File) {
    const bytes = new Uint8Array(await file.arrayBuffer())
    let binary = ''
    const step = 0x8000
    for (let i = 0; i < bytes.length; i += step) {
      binary += String.fromCharCode(...bytes.subarray(i, i + step))
    }
    return {
      name: file.name || 'file',
      media_type: file.type || 'application/octet-stream',
      data_base64: btoa(binary),
    }
  }

  function draftMessage(id: string, text: string, skills: string[], mentions: string[]) {
    const userId = crypto.randomUUID()
    const run = direct.row({ id: 'agr-' + crypto.randomUUID(), thread: id, user_id: userId,
      text, status: 'running', error: null, started_at: new Date().toISOString(), ended_at: null })
    const input = direct.message(userId, run, 'user', text || (mentions.length ? '请根据我点名的文件处理。' : '请按本轮指定技能处理。'), messages.value.length + 1)
    input.skill_names = [...skills]
    input.mentions = [...mentions]
    return { run, input }
  }

  async function send(text: string, files: File[] = [], skills: string[] = [], mentions: string[] = []) {
    const id = await ensureSession()
    if (direct.directMode) {
      if (!direct.directThread(id)) return toast.error('此会话来自旧运行时，请新建对话使用 Deep Agents。')
      if (files.length) return toast.error('当前实验尚不支持附件。')
      if (busy.value || pending.value || plan.value) return toast.error('请先完成当前运行、计划或审批。')
      const typed = text || (mentions.length ? '请根据我点名的文件处理。' : '请按本轮指定技能处理。')
      let proposal: { mode: 'direct' | 'plan'; steps: string[] }
      try {
        proposal = await api.proposePlan({ text: typed, workspace: workspace.value, files: mentions })
      } catch (error) {
        showError(error)
        return
      }
      const { run, input } = draftMessage(id, text, skills, mentions)
      if (proposal.mode === 'plan' && proposal.steps.length) {
        messages.value.push(input)
        plan.value = { userId: input.id, text: input.content, skills: [...skills], mentions: [...mentions], steps: proposal.steps.join('\n') }
        return
      }
      handle({ event: 'run.started', data: { run, user_message: input } })
      return runDirect(id, run, input)
    }
    const attachments = await Promise.all(files.map(fileToAttachment))
    const steering = activeRunId.value !== null
    const stream = api.sendMessage(id, text, attachments, skills, permissionMode.value, handlerFor(id))
    if (steering) {
      try {
        await stream
      } catch (err) {
        toast.error(err instanceof ApiError ? err.message : '插话失败')
      }
      return
    }
    await consume(id, stream)
  }

  async function acceptPlan() {
    const current = plan.value
    const id = sessionId.value
    if (!current || !id) return
    const steps = current.steps.split('\n').map((step) => step.trim()).filter(Boolean).slice(0, 6)
    if (!steps.length) return toast.error('计划至少要有一步')
    plan.value = null
    const input = messages.value.find((item) => item.id === current.userId) ?? null
    const run = direct.row({ id: 'agr-' + crypto.randomUUID(), thread: id, user_id: current.userId,
      text: current.text, status: 'running', error: null, started_at: new Date().toISOString(), ended_at: null })
    if (input) input.run_id = run.id
    handle({ event: 'run.started', data: { run, user_message: input ?? direct.message(current.userId, run, 'user', current.text, messages.value.length + 1) } })
    return runDirect(id, run, input, steps)
  }

  function cancelPlan() {
    const current = plan.value
    if (!current) return
    messages.value = messages.value.filter((item) => item.id !== current.userId)
    plan.value = null
  }

  async function confirm(choice: 'once' | 'session' | 'reject') {
    const p = pending.value
    const id = sessionId.value
    if (!p || !id) return
    if (direct.directThread(id)) {
      if (busy.value) return
      choices.push(choice === 'reject' ? 'reject' : 'approve')
      pending.value = direct.approval(reviews, p.run_id, choices)
      if (pending.value) return
      return runDirect(id, runsById.value[p.run_id]!, null)
    }
    pending.value = null
    activeRunId.value = p.run_id
    await consume(id, api.confirm(p.run_id, p.tool_call_id, choice, handlerFor(id)))
  }

  async function cancel() {
    if (!activeRunId.value) return
    if (sessionId.value && direct.directThread(sessionId.value)) {
      await direct.agentRequest('/runs/' + activeRunId.value + '/cancel', { method: 'POST' })
    } else await api.cancelRun(activeRunId.value)
  }

  async function setFeedback(messageId: string, feedback: MessageFeedback | null) {
    const saved = sessionId.value && direct.directThread(sessionId.value)
      ? await direct.agentRequest<{message_id: string; feedback: MessageFeedback | null}>('/threads/' + sessionId.value + '/feedback/' + encodeURIComponent(messageId),
          { method: 'PUT', body: JSON.stringify(feedback) })
      : await api.updateMessageFeedback(messageId, feedback)
    const message = messages.value.find((item) => item.id === saved.message_id)
    if (message) message.feedback = saved.feedback
  }

  return {
    sessionId,
    messages,
    runs,
    runsById,
    toolStepsByRun,
    pending,
    draft,
    thinking,
    activeRunId,
    permissionMode,
    workspace,
    loading,
    busy,
    reset,
    open,
    ensureSession,
    plan,
    send,
    acceptPlan,
    cancelPlan,
    confirm,
    cancel,
    setFeedback,
  }
})

if (import.meta.hot) {
  import.meta.hot.accept(acceptHMRUpdate(useChatStore, import.meta.hot))
}
