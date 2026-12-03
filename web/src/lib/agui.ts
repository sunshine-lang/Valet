import type { AgentSubscriber, ResumeEntry } from '@ag-ui/client'
import type { AgentConfig, ChatSession, Message, MessageFeedback, PendingConfirmation, Run, Step, ToolCall } from './types'

export const directMode = import.meta.env.MODE === 'agui'
export const directThread = (id: string) => id.startsWith('ag-')
const base = '/api/agent'
export class AgentRequestError extends Error {
  readonly status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export async function agentRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(base + path, { ...init, headers: { 'Content-Type': 'application/json' } })
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    throw new AgentRequestError(response.status, body?.detail ?? 'Deep Agents 请求失败')
  }
  return response.json()
}

let saving: Promise<unknown> | undefined
export function saveDirectConfig(config: AgentConfig & { api_key?: string }) {
  const body = JSON.stringify(config)
  const write = (saving ?? Promise.resolve()).catch(() => undefined).then(() =>
    agentRequest<{config: AgentConfig}>('/config', {method: 'PUT', body}))
  saving = write
  const clear = () => { if (saving === write) saving = undefined }
  void write.then(clear, clear)
  return write
}

interface Turn {
  id: string; thread: string; user_id: string; text: string
  config_snapshot?: Run['config_snapshot']; skill_names?: string[]
  file_mentions?: string[]
  undone?: boolean
  started_at: string; ended_at: string | null; status: Run['status']; error: string | null
}
interface Review { id: string; actions: { id: string; name: string; args: Record<string, unknown> }[] }
interface Snapshot {
  session: ChatSession; turns: Turn[]; pending: Review[]; rejected: string[]
  feedback: Record<string, MessageFeedback | null>
  messages: {id: string; role: Message['role']; content?: string; toolCallId?: string
    toolCalls?: {id: string; function: {name: string; arguments: string}}[]}[]
}

export function row(t: Turn): Run {
  return { id: t.id, session_id: t.thread, input_text: t.text, started_at: t.started_at,
    ended_at: t.ended_at, status: t.status, error: t.error, stop_reason: null, config_snapshot: t.config_snapshot ?? null,
    llm_calls: 0, tool_calls: 0, input_tokens: 0, output_tokens: 0, cost_cny: 0,
    duration_ms: t.ended_at ? Date.parse(t.ended_at) - Date.parse(t.started_at) : null, undone: Boolean(t.undone) }
}

export function toolStep(run: Run, call: ToolCall, seq: number): Step {
  let input: unknown = call.arguments
  try { input = JSON.parse(call.arguments) } catch { /* arguments are still streaming */ }
  return { id: run.id + ':' + call.id, run_id: run.id, seq, type: 'tool_call', name: call.name,
    status: 'running', input, output: null, error: null,
    attributes: { agui: true, 'gen_ai.tool.call.id': call.id },
    input_tokens: null, output_tokens: null, cost_cny: null, started_at: run.started_at,
    ended_at: null, duration_ms: null }
}

export function message(id: string, run: Run, role: Message['role'], content: string, seq: number): Message {
  return { id, run_id: run.id, session_id: run.session_id, role, content, seq, created_at: run.started_at,
    attachments: null, skill_names: null, mentions: null, feedback: null, reasoning: null, tool_name: null, tool_calls: null, tool_call_id: null }
}

export function project(snap: Snapshot) {
  const runs = snap.turns.map(row)
  const selected = new Map(snap.turns.map(t => [t.user_id, t.skill_names ?? []]))
  const mentioned = new Map(snap.turns.map(t => [t.user_id, t.file_mentions ?? []]))
  const owners = new Map(snap.turns.map((t, i) => [t.user_id, runs[i]!]))
  const messages: Message[] = []
  const steps = new Map<string, Step>()
  let run: Run | undefined
  for (const raw of snap.messages) {
    if (raw.role === 'user') run = owners.get(raw.id)
    if (!run) continue
    const m = message(raw.id, run, raw.role, raw.content ?? '', messages.length + 1)
    if (raw.role === 'user') {
      m.skill_names = selected.get(raw.id) ?? []
      m.mentions = mentioned.get(raw.id) ?? []
    }
    m.feedback = snap.feedback[raw.id] ?? null
    if (raw.role === 'assistant') {
      run.llm_calls++
      m.tool_calls = raw.toolCalls?.map(c => ({ id: c.id, ...c.function })) ?? null
      for (const call of m.tool_calls ?? []) {
        const step = toolStep(run, call, steps.size + 1)
        steps.set(step.id, step)
      }
    }
    if (raw.role === 'tool') {
      m.tool_call_id = raw.toolCallId ?? null
      const step = steps.get(run.id + ':' + m.tool_call_id)
      if (step) {
        m.tool_name = step.name
        const rejected = snap.rejected.includes(m.tool_call_id!)
        if (rejected) m.content = JSON.stringify({error: 'rejected_by_user', message: m.content})
        step.status = rejected ? 'rejected' : 'ok'
        step.output = m.content
        run.tool_calls++
      }
    }
    messages.push(m)
  }
  // An accepted input can precede its first LangGraph checkpoint.
  for (const t of snap.turns) {
    if (!messages.some(m => m.id === t.user_id)) {
      const pending = message(t.user_id, owners.get(t.user_id)!, 'user', t.text, messages.length + 1)
      pending.skill_names = selected.get(t.user_id) ?? []
      pending.mentions = mentioned.get(t.user_id) ?? []
      messages.push(pending)
    }
  }
  return { session: snap.session, runs, messages, steps: [...steps.values()], reviews: snap.pending }
}

export const loadThread = async (id: string) => project(await agentRequest<Snapshot>('/threads/' + id))

export function approval(reviews: Review[], runId: string, choices: string[]): PendingConfirmation | null {
  const actions = reviews.flatMap(r => r.actions)
  const action = actions[choices.length]
  return action ? { run_id: runId, tool_call_id: action.id, tool_name: action.name,
    arguments: action.args, reason: 'Deep Agents 请求执行 ' + action.name, step_id: runId + ':' + action.id } : null
}
export function decisions(reviews: Review[], choices: string[]): ResumeEntry[] {
  let i = 0
  return reviews.map(r => ({ interruptId: r.id, status: 'resolved',
    payload: { decisions: r.actions.map(() => ({ type: choices[i++] })) } }))
}
export type DirectDetail = Awaited<ReturnType<typeof loadThread>>

export async function execute(threadId: string, run: Run, input: Message | null, resume: ResumeEntry[] | undefined,
  update: (step: Step) => void, delta: (text: string) => void, workspace = '', continueFrom = '', permission = 'assist', reasoning?: (text: string) => void) {
  await saving
  const { HttpAgent } = await import('@ag-ui/client')
  const agent = new HttpAgent({ url: base, threadId,
    headers: { 'X-Valet-Time-Zone': Intl.DateTimeFormat().resolvedOptions().timeZone },
    initialMessages: input ? [{ id: input.id, role: 'user', content: input.content }] : [] })
  const calls = new Map<string, Step>()
  const subscriber: AgentSubscriber = {
    onTextMessageContentEvent: ({ event }) => delta(event.delta),
    onToolCallStartEvent: ({ event }) => {
      const step = toolStep(run, { id: event.toolCallId, name: event.toolCallName, arguments: '{}' }, calls.size + 1)
      calls.set(event.toolCallId, step); update(step)
    },
    onToolCallArgsEvent: ({ event, partialToolCallArgs }) => {
      const step = calls.get(event.toolCallId)
      if (step) { step.input = partialToolCallArgs; update({ ...step }) }
    },
    onToolCallEndEvent: ({ event, toolCallArgs }) => {
      const step = calls.get(event.toolCallId)
      if (step) { step.input = toolCallArgs; update({ ...step }) }
    },
    onToolCallResultEvent: ({ event }) => {
      const step = calls.get(event.toolCallId)
      if (step) { step.output = event.content; step.status = 'ok'; update({ ...step }) }
    },
    onRunErrorEvent: ({ event }) => { throw new Error(event.message) },
    onReasoningMessageContentEvent: ({ event }) => reasoning?.(event.delta),
  }
  const props: Record<string, unknown> = input ? {
    skills: [...(input.skill_names ?? [])],
    files: [...(input.mentions ?? [])],
    workspace,
    permission,
  } : {}
  if (continueFrom) props.continue_from = continueFrom
  const runId = continueFrom || !input ? 'agr-' + crypto.randomUUID() : run.id
  await agent.runAgent({ runId, resume, forwardedProps: JSON.parse(JSON.stringify(props)) }, subscriber)
}
