import type { Message, Run, Step, ToolCall } from './types'

export interface RunGroup {
  key: string
  run: Run | undefined
  users: Message[]
  assistant: Message[]
  lastAssistant?: Message
  toolWarning?: string
}

export function toolResultStatus(name: string, result: unknown) {
  const r = result as Record<string, unknown> | null
  if (r && typeof r === 'object' && 'error' in r) {
    if (r.error === 'write_unconfirmed') return 'uncertain'
    if (r.error === 'dependency_failed' || r.error === 'skipped') return 'skipped'
    if (r.error === 'timeout') return 'timeout'
    if (r.error === 'blocked') return 'blocked'
    if (r.error === 'rejected_by_user') return 'rejected'
    if (r.error === 'interrupted') return 'cancelled'
    return 'error'
  }
  if (r?.reused === true && ['write_file', 'str_replace'].includes(name)) return 'reused'
  if (r && typeof r === 'object' && typeof r.process_id === 'string') {
    if (r.status === 'running') return 'background'
    if (r.status === 'timed_out') return 'timeout'
    if (r.status === 'terminated') return 'cancelled'
    if (typeof r.exit_code === 'number' && r.exit_code !== 0) return 'error'
  }
  return 'ok'
}

const toolWarnings: Partial<Record<ReturnType<typeof toolResultStatus>, string>> = {
  error: '工具失败', timeout: '工具超时', blocked: '操作被拦截', rejected: '操作已拒绝',
  uncertain: '写入待核对', skipped: '有步骤跳过', cancelled: '工具已中止',
}

export function groupMessages(messages: Message[], runs: Record<string, Run>) {
  const groups: RunGroup[] = []
  const byRun = new Map<string, RunGroup>()
  for (const message of messages) {
    const id = message.run_id
    if (message.role === 'tool') {
      const owner = id ? byRun.get(id) : groups.at(-1)
      if (!owner || owner.toolWarning || !message.content) continue
      let result: unknown
      try { result = JSON.parse(message.content) } catch { continue }
      const status = toolResultStatus(message.tool_name ?? '', result)
      owner.toolWarning = toolWarnings[status]
      continue
    }
    // 有编号时严格按轮归属，只有旧的无编号回复可以跟随相邻提问。
    let group = id ? byRun.get(id) : message.role === 'assistant' ? groups.at(-1) : undefined
    if (!group) {
      group = { key: id ?? message.id, run: id ? runs[id] : undefined, users: [], assistant: [] }
      groups.push(group)
      if (id) byRun.set(id, group)
    }
    if (message.role === 'user') group.users.push(message)
    else {
      group.assistant.push(message)
      group.lastAssistant = message
    }
  }
  return groups
}

// 默认只显示可从记录直接得出的内容，完整参数和结果保留在相邻页签。
export function stepSummary(step: Pick<Step, 'input' | 'output' | 'type' | 'name'>) {
  const input = step.input as { path?: unknown; messages?: unknown[] } | null
  const output = step.output as { content?: unknown; tool_calls?: ToolCall[]; truncated?: boolean } | null
  const lines: { label: string; text: string }[] = []
  if (step.type === 'llm_call') {
    lines.push({ label: '模型', text: step.name })
    if (Array.isArray(input?.messages)) {
      lines.push({ label: '输入', text: input.messages.length + ' 条消息' })
    }
  } else if (typeof input?.path === 'string') {
    lines.push({ label: '路径', text: input.path })
  }
  if (typeof output?.content === 'string' && output.content.trim()) {
    const content = Array.from(output.content)
    const suffix = output.truncated || content.length > 600 ? '\n…（节选）' : ''
    lines.push({ label: '输出', text: content.slice(0, 600).join('') + suffix })
  }
  if (Array.isArray(output?.tool_calls) && output.tool_calls.length) {
    lines.push({ label: '请求调用', text: output.tool_calls.map(call => call.name).join('、') })
  }
  return lines
}
