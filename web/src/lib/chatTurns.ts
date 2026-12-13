import type { Message, Run } from './types'

export interface RunGroup {
  key: string
  run: Run | undefined
  users: Message[]
  assistant: Message[]
  lastAssistant?: Message
}

export function groupMessages(messages: Message[], runs: Record<string, Run>) {
  const groups: RunGroup[] = []
  const byRun = new Map<string, RunGroup>()
  for (const message of messages) {
    if (message.role === 'tool') continue
    const id = message.run_id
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
