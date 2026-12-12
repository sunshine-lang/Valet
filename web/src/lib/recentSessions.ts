import type { ChatSession, Run } from './types'

export function recentSessionMatches(rows: ChatSession[], query: string) {
  const needle = query.trim().toLowerCase()
  return needle ? rows.filter(row => row.title.toLowerCase().includes(needle)) : rows
}

const shortDate = new Intl.DateTimeFormat('zh-CN', { month: '2-digit', day: '2-digit' })
const shortTime = new Intl.DateTimeFormat('zh-CN', { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })

export function sessionStamp(iso: string, now = new Date()) {
  const updated = new Date(iso)
  if (Number.isNaN(updated.getTime())) return ''
  return updated.toDateString() === now.toDateString() ? shortTime.format(updated) : shortDate.format(updated)
}

// 历史记录和实时事件可能交错到达，不能按缓存的插入顺序确定当前轮次。
export function latestSessionRuns(runs: Run[]) {
  const latest = new Map<string, Run>()
  for (const run of runs) {
    const previous = latest.get(run.session_id)
    if (!previous || Date.parse(run.started_at) > Date.parse(previous.started_at)) {
      latest.set(run.session_id, run)
    }
  }
  return latest
}
