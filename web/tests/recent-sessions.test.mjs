import assert from 'node:assert/strict'
import { test } from 'node:test'
import { recentSessionMatches, latestSessionRuns, sessionStamp } from '../src/lib/recentSessions.ts'

test('只搜索已加载的会话标题，忽略大小写和两端空格，保留同名会话顺序', () => {
  const rows = [
    { id: 'a', title: 'Valet 代码检查', content: '正文中的附件' },
    { id: 'b', title: '周会纪要' },
    { id: 'c', title: 'Valet 代码检查' },
  ]
  assert.deepEqual(recentSessionMatches(rows, '  vAlet 代码 '), [rows[0], rows[2]])
  assert.deepEqual(recentSessionMatches(rows, '附件'), [])
  assert.deepEqual(recentSessionMatches(rows, '.*'), [])
  assert.deepEqual(recentSessionMatches(rows, ' '), rows)
  assert.deepEqual(recentSessionMatches([], 'Valet'), [])
})

test('同一会话只取最新一轮状态，旧轮晚到不会恢复已失效的审批提示', () => {
  const current = { session_id: 'a', started_at: '2026-12-13T00:00:02Z', status: 'completed' }
  const other = { session_id: 'b', started_at: '2026-12-13T00:00:00Z', status: 'running' }
  const old = { session_id: 'a', started_at: '2026-12-13T00:00:01Z', status: 'awaiting_confirmation' }
  const latest = latestSessionRuns([current, other, old])
  assert.equal(latest.get('a'), current)
  assert.equal(latest.get('b'), other)
  assert.equal(latest.get('unknown'), undefined)
})

test('会话时间按用户本地日期区分当日和历史，不显示无效时间', () => {
  const today = new Date(2026, 11, 13, 9)
  assert.equal(sessionStamp('2026-12-13T08:10:00', today), '08:10')
  assert.equal(sessionStamp('2026-12-12T23:59:00', today), '12/12')
  assert.equal(sessionStamp('invalid', today), '')
})
