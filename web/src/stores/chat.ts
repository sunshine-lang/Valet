import { acceptHMRUpdate, defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { toast } from 'vue-sonner'
import { api, ApiError } from '@/lib/api'
import { composerState, type ComposerDraft } from '@/lib/composerState'
import type { Attachment, ChatSession, InputReceipt, Message, MessageFeedback, PendingConfirmation, Run, StreamEvent, WorkspaceFile, WriteReceipt } from '@/lib/types'
import { useSessionsStore } from './sessions'
import { useTraceStore } from './traces'

interface Outgoing {
  id: string
  sid: string
  target: string | null
  text: string
  files: (File | Attachment)[]
  encoded?: Parameters<typeof api.sendMessage>[2]
  skills: string[]
  permission: 'ask' | 'assist' | 'full'
  state: 'waiting' | 'sending' | 'checking' | 'failed' | 'unknown'
  error?: string
}

type StartStream = (receive: (event: StreamEvent) => void) => Promise<void>
type Permission = Outgoing['permission']

function verifyReceipt(item: Outgoing, receipt: InputReceipt) {
  if (!receipt.accepted || !receipt.run_id || receipt.client_message_id !== item.id ||
      receipt.session_id !== item.sid || !['pending', 'submitted', 'discarded'].includes(receipt.state) ||
      (receipt.user_message?.client_message_id && receipt.user_message.client_message_id !== item.id)) {
    throw new Error('收到的回执与当前消息不符')
  }
}

function stricter(a: Permission, b: Permission): Permission {
  if (a === 'ask' || b === 'ask') return 'ask'
  return a === 'full' && b === 'full' ? 'full' : 'assist'
}

export const useChatStore = defineStore('chat', () => {
  const sessionId = ref<string | null>(null)
  const messages = ref<Message[]>([])
  const outputs = ref<WorkspaceFile[]>([])
  const writeReceipts = ref<WriteReceipt[]>([])
  const writesDirty = ref(false)
  let fileRequest = 0
  const runs = ref<Run[]>([])
  const pending = ref<PendingConfirmation | null>(null)
  const draft = ref<{ runId: string; text: string } | null>(null)
  const thinking = ref<{ runId: string; text: string } | null>(null)
  const activeRunId = ref<string | null>(null)
  const loading = ref(false)
  const syncFailed = ref(false)
  // 切换会话不会取消已发出的操作，按原运行和审批步骤防止重复提交。
  const cancelling = ref(new Set<string>())
  const decisions = ref(new Set<string>())
  const stopping = computed(() => !!activeRunId.value && cancelling.value.has(activeRunId.value))
  const deciding = computed(() => !!pending.value && decisions.value.has(pending.value.step_id))
  const sessionPermission = ref<Permission>('assist')
  const permissionChoices = ref(new Map<string | null, Permission>())
  const resuming = new Set<string>()

  // 未发送的输入只保留在本页。null 对应新对话，和已有会话分别编辑。
  const composerDrafts = ref(new Map<string | null, ComposerDraft>())
  const focusNewChat = ref(false)
  function draftFor(id: string | null) {
    if (!composerDrafts.value.has(id)) composerDrafts.value.set(id, { text: '', files: [], skills: [] })
    return composerDrafts.value.get(id)!
  }

  // 未确认的发送只保留在本页内存，切换会话时按会话隔离。
  const outbox = ref<Outgoing[]>([])
  const outgoing = computed(() => outbox.value.filter(item => item.sid === sessionId.value))
  const pendingInputs = ref<InputReceipt[]>([])
  const inputAction = ref<string | null>(null)
  const inputRequests = new Map<string, string>()
  const creating = ref(new Map<string, string>()) // 尚未确认创建的会话 ID → 首发时间
  const streams = ref(new Set<string>())
  const isStreaming = (runId: string) => streams.value.has(runId)
  let revision = 0
  let latestSync = 0
  let openingEvents: Array<() => void> | null = null
  let poll: ReturnType<typeof setTimeout> | undefined

  const traces = useTraceStore()
  const sessionsStore = useSessionsStore()

  function hasDraft(id: string | null) {
    const draft = composerDrafts.value.get(id)
    return !!draft && composerState(draft.text, draft.files.length, draft.skills.length).hasDraft
  }

  // 标题只取已经点击发送的内容，移除本地副本后不再保留原文。
  const recentSessions = computed(() => {
    const local: ChatSession[] = []
    for (const [id, time] of creating.value) {
      const first = outbox.value.find(row => row.sid === id)
      if (!first && !hasDraft(id)) continue
      const title = (first?.text || first?.files[0]?.name || '新对话').replace(/\n/g, ' ').slice(0, 40)
      local.push({ id, title, created_at: time, updated_at: time })
    }
    if (!local.length) return sessionsStore.sessions
    // 创建可能已落库但回执尚未到达，同一编号只保留一行。
    const ids = new Set(local.map(row => row.id))
    return [...local.reverse(), ...sessionsStore.sessions.filter(row => !ids.has(row.id))]
  })

  function isCreating(id: string) {
    return creating.value.has(id) && outbox.value.some(item => item.sid === id && item.state === 'sending')
  }

  function sessionLabel(id: string | null) {
    const item = outbox.value.find(row => row.sid === id)
    if (item?.state === 'failed') return '待重试'
    if (item?.state === 'unknown') return '待核对'
    if (id && isCreating(id)) return '创建中'
    return hasDraft(id) ? '草稿' : ''
  }

  const busy = computed(() => activeRunId.value !== null)
  // 上次已生效的权限、待发输入和用户刚选的下一次权限有各自的生命周期。
  const permissionLimit = computed<Permission>(() => outgoing.value.reduce<Permission>(
    (limit, item) => stricter(limit, item.permission),
    busy.value ? sessionPermission.value : 'full',
  ))
  const permissionMode = computed<Permission>({
    get() {
      const mode = permissionChoices.value.get(sessionId.value)
        ?? outgoing.value.at(-1)?.permission ?? sessionPermission.value
      return stricter(mode, permissionLimit.value)
    },
    set(mode) {
      permissionChoices.value.set(sessionId.value, stricter(mode, permissionLimit.value))
    },
  })
  const runsById = computed(() => Object.fromEntries(runs.value.map((r) => [r.id, r])))
  const recovery = computed(() => {
    const run = runs.value.at(-1)
    if (run?.status !== 'failed' || busy.value || pending.value || inputAction.value ||
        outgoing.value.length || loading.value || syncFailed.value || writesDirty.value) return null
    switch (run.stop_reason) {
      case 'empty_response':
      case 'incomplete_response':
      case 'stream_idle':
      case 'run_timeout':
        return { runId: run.id, action: 'answer' as const }
      case 'answer_only_failed':
      case 'tool_call_conflict':
        return null
    }
    const history = messages.value.filter(m => m.run_id === run.id)
    const users = history.filter(m => m.role === 'user')
    if (users.length !== 1 || !users[0]) return null
    const usedTools = run.tool_calls > 0 || history.some(m => m.role === 'tool' || m.tool_calls?.length) ||
      writeReceipts.value.some(item => item.run_id === run.id)
    return { runId: run.id, action: 'rerun' as const, message: users[0], usedTools }
  })

  function readPermission(sid: string, mode: Permission = 'assist') {
    sessionPermission.value = mode
    // 恢复期间切走或断线时，下一次成功加载该会话仍要核对原有选择，不能自动提权。
    if (resuming.delete(sid)) {
      const choice = permissionChoices.value.get(sid)
      if (choice && stricter(choice, mode) !== choice) permissionChoices.value.delete(sid)
    }
  }

  function reset() {
    clearTimeout(poll)
    revision++
    openingEvents = null
    loading.value = false
    syncFailed.value = false
    pendingInputs.value = []
    inputAction.value = null
    sessionId.value = null
    messages.value = []
    outputs.value = []
    writeReceipts.value = []
    writesDirty.value = false
    fileRequest++
    runs.value = []
    pending.value = null
    draft.value = null
    thinking.value = null
    activeRunId.value = null
    sessionPermission.value = 'assist'
  }

  async function refreshOutputs(id: string) {
    const request = ++fileRequest
    try {
      const { files } = await api.listFiles(id)
      if (request === fileRequest && sessionId.value === id) {
        outputs.value = files.filter(file => file.zone === 'outputs')
      }
    } catch {
      // 文件列表暂时不可用时保留当前会话已显示的下载链接。
    }
  }

  // 收件确认后首次查询也可能失败，此时还不知道有没有活动运行。
  function checkLater(id: string) {
    clearTimeout(poll)
    const detached = activeRunId.value && !isStreaming(activeRunId.value)
    // 放弃待处理消息等操作也会使之前的快照过期，不能漏掉刚结束的写入。
    if ((syncFailed.value || detached || (writesDirty.value && !busy.value)) && typeof window !== 'undefined') {
      poll = setTimeout(() => void sync(id), 2000)
    }
  }

  async function sync(id: string, outputsCurrent = false) {
    if (sessionId.value !== id) return
    clearTimeout(poll)
    const token = ++revision
    latestSync = token
    try {
      const detail = await api.getSession(id)
      if (sessionId.value !== id || token !== revision) return
      syncFailed.value = false
      messages.value = detail.messages
      runs.value = detail.runs
      pending.value = detail.pending_confirmation
      for (const run of detail.runs) {
        if (run.status !== 'running') cancelling.value.delete(run.id)
        traces.upsertRun(run)
      }
      const active = detail.runs.find(r => r.status === 'running')?.id ?? null
      if (!active && !loading.value && !outputsCurrent) void refreshOutputs(id)
      activeRunId.value = active
      writeReceipts.value = detail.write_receipts ?? []
      writesDirty.value = !!active && (writesDirty.value || writeReceipts.value.some(item => item.run_id === active) ||
        detail.messages.some(m => m.run_id === active && m.tool_calls?.some(call => isWriteTool(call.name))))
      pendingInputs.value = detail.pending_inputs ?? []
      // 回执查询或发送请求断开后，会话快照本身也能证明服务端已保存。
      const local = outgoing.value[0]
      let mode = detail.session.permission_mode ?? 'assist'
      if (local) {
        const saved = [...detail.messages, ...pendingInputs.value].find(m => m.client_message_id === local.id)
        if (saved) {
          // 服务端先读会话再读输入，二者可能跨越本次提交。旧权限不能覆盖已确认的收紧。
          mode = stricter(mode, local.permission)
          release(local, saved.run_id, false)
        }
      }
      readPermission(id, mode)
    } catch {
      if (sessionId.value === id && token === revision) syncFailed.value = true
    } finally {
      if (sessionId.value === id && token === latestSync) checkLater(id)
    }
  }

  async function open(id: string) {
    if (sessionId.value === id) {
      if (syncFailed.value && !loading.value) await sync(id)
      return
    }
    reset()
    sessionId.value = id
    inputAction.value = inputRequests.get(id) ?? null
    // 首发尚未拿到建会话回执，本页已有完整的发送条目和草稿。此时查详情会误报 404。
    if (creating.value.has(id)) return
    void refreshOutputs(id)
    loading.value = true
    // 切回会话时，先装入历史，再按到达顺序合并仍在传输的事件。
    const events: Array<() => void> = []
    openingEvents = events
    await sync(id)
    if (openingEvents !== events) return
    openingEvents = null
    loading.value = false
    for (const apply of events) apply()
    checkLater(id)
  }

  function afterHistory(apply: () => void) {
    if (openingEvents) openingEvents.push(apply)
    else apply()
  }

  function addMessage(m: Message) {
    if (m.client_message_id) {
      pendingInputs.value = pendingInputs.value.filter(p => p.client_message_id !== m.client_message_id)
      const local = outgoing.value.find(item => item.id === m.client_message_id)
      if (local) release(local, m.run_id)
    }
    if (messages.value.some(prev => prev.id === m.id ||
        (m.client_message_id && prev.client_message_id === m.client_message_id))) return
    messages.value.push(m)
  }

  function receiveInput(receipt: InputReceipt) {
    const id = receipt.client_message_id
    pendingInputs.value = pendingInputs.value.filter(item => item.client_message_id !== id)
    if (receipt.state === 'pending' && !messages.value.some(m => m.client_message_id === id)) {
      pendingInputs.value.push(receipt)
    }
    if (receipt.user_message) addMessage(receipt.user_message)
  }

  function upsertRun(run: Run) {
    const i = runs.value.findIndex((r) => r.id === run.id)
    const previous = runs.value[i]
    if (previous) {
      runs.value[i] = { ...previous, ...run, config_snapshot: run.config_snapshot ?? previous.config_snapshot }
    } else runs.value.push(run)
    traces.upsertRun(run)
  }

  function isWriteTool(name: string) {
    return name === 'write_file' || name === 'str_replace'
  }

  async function reconcileApproval(sid: string, runId: string) {
    // 新消息的事件流不包含旧审批的终态。只补查旧轮，避免整份历史冲掉新回复。
    try {
      const { run } = await api.getRun(runId)
      if (sessionId.value !== sid || runsById.value[runId]?.status !== 'awaiting_confirmation') return
      if (run.session_id !== sid || run.id !== runId) throw new Error('运行不匹配')
      upsertRun(run)
    } catch {
      if (sessionId.value === sid && runsById.value[runId]?.status === 'awaiting_confirmation') {
        await sync(sid)
      }
    }
  }

  function handle(e: StreamEvent) {
    // 草稿和步骤不改变正式消息、收件状态或当前运行，不应打断切回会话时的加载。
    if (e.event !== 'message.delta' && e.event !== 'message.thinking' &&
        e.event !== 'step.started' && e.event !== 'step.completed') revision++
    switch (e.event) {
      case 'input.received':
        receiveInput(e.data)
        // 首页首发丢失 run.started 时，侧边栏也要换成服务端保存的标题。
        if (e.data.user_message?.seq === 1) void sessionsStore.refresh()
        break
      case 'run.started':
        if (pending.value && pending.value.run_id !== e.data.run.id) {
          void reconcileApproval(e.data.run.session_id, pending.value.run_id)
        }
        upsertRun(e.data.run)
        addMessage(e.data.user_message)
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
        addMessage(e.data)
        if (e.data.role === 'assistant') {
          draft.value = null
          thinking.value = null
        }
        break
      case 'step.started':
      case 'step.completed':
        traces.upsertStep(e.data)
        // 工具步骤只说明尝试过写入，实际结果以服务端的会话回执为准。
        if (e.data.type === 'tool_call' && isWriteTool(e.data.name)) {
          writesDirty.value = true
        }
        break
      case 'confirmation.required':
        pending.value = e.data
        break
      case 'run.finished':
        upsertRun(e.data)
        void refreshOutputs(e.data.session_id)
        if (activeRunId.value !== e.data.id) break
        activeRunId.value = null
        draft.value = null
        if (pendingInputs.value.length || writesDirty.value) void sync(e.data.session_id, true)
        break
    }
  }

  function release(item: Outgoing, target: string | null, applyPermission = true) {
    if (!outbox.value.some(d => d.id === item.id)) return
    item.encoded = undefined
    if (applyPermission && sessionId.value === item.sid) {
      // 收件立即放行下一条，但权限和运行事件一起排在历史快照之后。
      const permission = item.permission
      const followUp = !!item.target
      afterHistory(() => {
        sessionPermission.value = followUp ? stricter(sessionPermission.value, permission) : permission
      })
    }
    outbox.value = outbox.value.filter(d => d.id !== item.id)
    void sendNext(item.sid, target)
  }

  async function consume(sid: string, start: StartStream, item?: Outgoing) {
    let streamRun: string | null = null
    let finished = false
    let accepted = false
    let reload = false
    try {
      await start((event) => {
        if (item && event.event === 'input.received') verifyReceipt(item, event.data)
        if (item && event.event === 'run.started') {
          const { run, user_message } = event.data
          if (run.session_id !== sid || (user_message.client_message_id && user_message.client_message_id !== item.id)) {
            throw new Error('收到的运行与当前消息不符')
          }
        }
        if (event.event === 'run.started' || event.event === 'run.resumed') {
          streamRun = event.data.run.id
          streams.value.add(streamRun)
        }
        if (event.event === 'run.finished') {
          finished = true
          cancelling.value.delete(event.data.id)
        }
        if (sessionId.value === sid) afterHistory(() => handle(event))
        else if (event.event === 'step.started' || event.event === 'step.completed') traces.upsertStep(event.data)
        else if (event.event === 'run.finished') traces.upsertRun(event.data)

        if (event.event === 'input.received') reload = !isStreaming(event.data.run_id)
        if (event.event === 'run.started' || event.event === 'input.received') {
          if (item && !accepted) {
            const target = event.event === 'run.started' ? event.data.run.id : event.data.run_id
            // 收件确认就放行下一条，不能等模型回答完才允许插话。
            release(item, target)
          }
          accepted = true
        }
      })
      if (!accepted && !streamRun) throw new Error('未收到发送回执')
    } catch (err) {
      if (item && !accepted) {
        if (!outbox.value.some(d => d.id === item.id)) return
        if (err instanceof ApiError && err.status >= 400 && err.status < 500 && err.status !== 408) {
          item.state = 'failed'
          item.error = err.message
        } else {
          await lookup(item)
        }
      } else {
        reload = true
        toast.error(err instanceof ApiError ? err.message : '连接中断，正在核对运行状态')
      }
    } finally {
      if (streamRun) streams.value.delete(streamRun)
      if (streamRun && !finished) reload = true
      if (reload && sessionId.value === sid) {
        if (streamRun && streamRun === activeRunId.value) {
          draft.value = null
          thinking.value = null
        }
        await sync(sid)
      }
      if (streamRun) {
        sessionsStore.refresh()
      }
    }
  }

  async function fileToAttachment(file: File | Attachment, sid: string) {
    const existing = 'media_type' in file
    const bytes = new Uint8Array(existing ? await api.readAttachment(sid, file.path) : await file.arrayBuffer())
    let binary = ''
    const step = 0x8000
    for (let i = 0; i < bytes.length; i += step) {
      binary += String.fromCharCode(...bytes.subarray(i, i + step))
    }
    return {
      name: file.name || 'file',
      media_type: (existing ? file.media_type : file.type) || 'application/octet-stream',
      data_base64: btoa(binary),
    }
  }

  async function lookup(item: Outgoing) {
    item.state = 'checking'
    try {
      const receipt = await api.getInput(item.sid, item.id)
      if (!outbox.value.includes(item)) return
      verifyReceipt(item, receipt)
      if (sessionId.value === item.sid) {
        afterHistory(() => handle({ event: 'input.received', data: receipt }))
        if (!isStreaming(receipt.run_id)) await sync(item.sid)
      }
      release(item, receipt.run_id)
    } catch (error) {
      item.state = error instanceof ApiError && error.status === 404 ? 'failed' : 'unknown'
      item.error = item.state === 'failed' ? '未查到回执，原内容已保留' : '暂时无法确认是否收到'
    }
  }

  async function sendNext(sid: string, target: string | null = null) {
    const item = outbox.value.find(d => d.sid === sid)
    if (!item || item.state !== 'waiting') return
    item.state = 'sending'
    item.target ??= target
    try {
      if (creating.value.has(sid)) {
        const created = await api.createSession(sid)
        if (!outbox.value.includes(item)) return
        creating.value.delete(sid)
        void sessionsStore.refresh(created)
      }
      // 首次编码后固定请求内容，重试不能重新读取可能已变化的历史附件。
      const files = item.encoded ?? await Promise.all(item.files.map(f => fileToAttachment(f, sid)))
      // 切走后仍可发往原会话，已删除或已核实收件的条目不能再发。
      if (!outbox.value.includes(item)) return
      item.encoded = files
      await consume(sid, emit => api.sendMessage(
        sid, item.text, files, item.skills, item.permission, emit, item.id, item.target,
      ), item)
    } catch (error) {
      item.state = 'failed'
      item.error = creating.value.has(sid) ? '创建对话失败，原内容已保留' :
        error instanceof ApiError ? error.message : '读取附件失败，原内容已保留'
    }
  }

  function send(text: string, files: (File | Attachment)[] = [], skills: string[] = []) {
    const permission = permissionMode.value
    permissionChoices.value.delete(sessionId.value)
    if (!sessionId.value) {
      const sid = crypto.randomUUID()
      // 在路由切换前保留输入框持有的对象。下一次回首页才分配新的临时草稿。
      const current = composerDrafts.value.get(null)
      if (current) {
        composerDrafts.value.set(sid, current)
        composerDrafts.value.delete(null)
      }
      creating.value.set(sid, new Date().toISOString())
      sessionId.value = sid
    }
    const sid = sessionId.value
    outbox.value.push({
      id: crypto.randomUUID(), sid, text, files: [...files], skills: [...skills],
      permission, target: activeRunId.value, state: 'waiting',
    })
    return sendNext(sid)
  }

  function sendDraft(input: ComposerDraft) {
    if (deciding.value || composerDrafts.value.get(sessionId.value) !== input) return
    const text = input.text.trim()
    if (!text && !input.files.length && !input.skills.length) return
    const sending = send(text, input.files.map(item => item.file), input.skills.map(skill => skill.name))
    // 已进入发送队列。清空的是本次提交的编辑版本，不等回执再操作输入框。
    input.text = ''
    input.files = []
    input.skills = []
    return sending
  }

  async function retry(item: Outgoing) {
    if (item.state === 'unknown') return lookup(item)
    if (item.state !== 'failed') return
    item.state = 'waiting'
    item.error = undefined
    await sendNext(item.sid)
  }

  function dismiss(item: Outgoing) {
    if (item.state === 'failed' || item.state === 'unknown') release(item, item.target, false)
  }

  function forgetSession(sid: string) {
    resuming.delete(sid)
    inputRequests.delete(sid)
    permissionChoices.value.delete(sid)
    composerDrafts.value.delete(sid)
    creating.value.delete(sid)
    outbox.value = outbox.value.filter(item => item.sid !== sid)
    if (sessionId.value === sid) reset()
  }

  function finishInputAction(sid: string, id: string) {
    if (inputRequests.get(sid) !== id) return
    inputRequests.delete(sid)
    if (sessionId.value === sid) inputAction.value = null
  }

  // 恢复时服务端取原输入与当前会话中较严格的一档。事件不含该值，单独核对，
  // 不用读取到的历史覆盖正在流入的消息。切换会话后放弃旧请求。
  async function checkResumedPermission(sid: string, id: string) {
    try {
      const { session } = await api.getSession(sid)
      if (sessionId.value !== sid || inputAction.value !== id) return
      readPermission(sid, session.permission_mode)
    } catch {
      if (sessionId.value !== sid || inputAction.value !== id) return
      syncFailed.value = true
      checkLater(sid)
    } finally {
      finishInputAction(sid, id)
    }
  }

  async function resolveInput(receipt: InputReceipt, action: 'continue' | 'discard') {
    const id = receipt.client_message_id
    const sid = receipt.session_id
    if (sid !== sessionId.value || inputAction.value || pending.value || busy.value || loading.value ||
        outgoing.value.length || syncFailed.value || !pendingInputs.value.some(item =>
          item.session_id === sid && item.client_message_id === id && item.state === 'pending')) return
    inputRequests.set(sid, id)
    inputAction.value = id
    try {
      if (action === 'continue') {
        resuming.add(sid)
        let checking: Promise<void> | undefined
        await consume(sid, emit => api.continueInput(sid, id, event => {
          emit(event)
          if (event.event === 'run.started') {
            if (sessionId.value === sid) checking = checkResumedPermission(sid, id)
            else finishInputAction(sid, id)
          }
        }))
        await checking
      } else {
        const updated = await api.discardInput(sid, id)
        if (sid === sessionId.value) afterHistory(() => handle({ event: 'input.received', data: updated }))
      }
    } catch (error) {
      toast.error(error instanceof ApiError ? error.message : '操作失败，请核对待处理消息')
      await sync(sid)
    } finally {
      finishInputAction(sid, id)
    }
  }

  async function confirm(choice: 'once' | 'session' | 'reject', stepId: string) {
    const p = pending.value
    const id = sessionId.value
    if (!p || !stepId || p.step_id !== stepId || !id || busy.value || outgoing.value.length ||
        loading.value || syncFailed.value || deciding.value || inputAction.value) return
    revision++
    decisions.value.add(stepId)
    try {
      await consume(id, emit => api.confirm(p.run_id, p.tool_call_id, stepId, choice, emit))
    } finally {
      decisions.value.delete(stepId)
    }
  }

  async function answerOnly(runId: string) {
    const id = sessionId.value
    if (!id || recovery.value?.action !== 'answer' || recovery.value.runId !== runId) return
    revision++
    activeRunId.value = runId
    await consume(id, emit => api.answerOnly(runId, emit))
  }

  async function cancel() {
    const id = activeRunId.value
    if (!id || stopping.value) return
    cancelling.value.add(id)
    try {
      if ((await api.cancelRun(id)).cancelled) return
    } catch {
      toast.error('无法确认任务已停止，请重新核对')
    }
    cancelling.value.delete(id)
    if (sessionId.value && activeRunId.value === id) await sync(sessionId.value)
  }

  async function setFeedback(messageId: string, feedback: MessageFeedback | null) {
    const saved = await api.updateMessageFeedback(messageId, feedback)
    const message = messages.value.find((item) => item.id === saved.message_id)
    if (message) message.feedback = saved.feedback
  }

  return {
    sessionId,
    messages,
    outputs,
    writeReceipts,
    recovery,
    runs,
    runsById,
    composerDrafts,
    creating,
    recentSessions,
    isCreating,
    sessionLabel,
    focusNewChat,
    draftFor,
    pending,
    draft,
    thinking,
    activeRunId,
    stopping,
    deciding,
    isStreaming,
    permissionChoices,
    sessionPermission,
    permissionLimit,
    permissionMode,
    loading,
    syncFailed,
    busy,
    reset,
    open,
    outgoing,
    pendingInputs,
    inputAction,
    resolveInput,
    retry,
    dismiss,
    forgetSession,
    sendDraft,
    send,
    confirm,
    answerOnly,
    cancel,
    setFeedback,
  }
})

if (import.meta.hot) {
  import.meta.hot.accept(acceptHMRUpdate(useChatStore, import.meta.hot))
}
