import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { test } from 'node:test'
import { createPinia } from 'pinia'
import ts from 'typescript'

const source = await readFile(new URL('../src/stores/sessions.ts', import.meta.url), 'utf8')
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
})
const require = createRequire(import.meta.url)

function sessionsWith(api) {
  const store = {}
  new Function('require', 'exports', outputText)(
    id => id === '@/lib/api' ? { api } : require(id), store,
  )
  return store.useSessionsStore(createPinia())
}

test('首页共用在途健康检查，列表成功不掩盖离线状态，重连后可正常使用', async () => {
  let attempts = 0
  const sessions = sessionsWith({
    async health() {
      if (++attempts === 1) throw new TypeError('offline')
      return { llm_configured: true }
    },
    async listSessions() { return [] },
  })
  await Promise.all([sessions.checkHealth(), sessions.checkHealth()])
  await sessions.refresh()
  assert.equal(attempts, 1)
  assert.equal(sessions.backendOnline, false)
  await sessions.checkHealth()
  assert.equal(sessions.backendOnline, true)
  assert.equal(sessions.llmConfigured, true)
})

test('会话刷新只采纳最新请求，旧的成功或失败都不能覆盖新结果', async () => {
  const stale = Promise.withResolvers()
  const failed = Promise.withResolvers()
  const calls = [stale.promise, failed.promise, [{ id: 'current' }]]
  const sessions = sessionsWith({ listSessions: async () => calls.shift() })
  const first = sessions.refresh()
  const second = sessions.refresh()
  await sessions.refresh()
  failed.reject(new TypeError('offline'))
  stale.resolve([{ id: 'old' }])
  await Promise.all([first, second])
  assert.deepEqual(sessions.sessions, [{ id: 'current' }])
  assert.equal(sessions.listFailed, false)
})

test('删除成功后迟到的旧列表不能恢复已删除的对话，列表失败不阻塞输入', async () => {
  const stale = Promise.withResolvers()
  const sessions = sessionsWith({
    async health() { return { llm_configured: true } },
    async deleteSession() {},
    async listSessions() { return stale.promise },
  })
  await sessions.checkHealth()
  sessions.sessions = [{ id: 'a' }, { id: 'b' }]
  const first = sessions.refresh()
  await sessions.remove('a')
  stale.resolve([{ id: 'a' }, { id: 'b' }])
  await first
  assert.deepEqual(sessions.sessions, [{ id: 'b' }])
  const unavailable = sessionsWith({
    async health() { return { llm_configured: true } },
    async listSessions() { throw new TypeError('list failed') },
  })
  await unavailable.checkHealth()
  await unavailable.refresh()
  assert.equal(unavailable.backendOnline, true)
  assert.equal(unavailable.listFailed, true)
})

test('已创建会话立即可见，列表请求较慢、失败或曾返回同一 ID 都不会丢失或重复', async () => {
  const slow = Promise.withResolvers()
  const pending = Promise.withResolvers()
  const session = { id: 'n', title: '新对话' }
  const replies = [slow.promise, pending.promise, [{ id: 'n', title: '核对时间表' }]]
  const sessions = sessionsWith({ listSessions: async () => replies.shift() })
  const old = sessions.refresh()
  const creating = sessions.refresh(session)
  assert.deepEqual(sessions.sessions, [session])
  slow.resolve([])
  await old
  pending.reject(new Error('offline'))
  await creating
  assert.equal(sessions.listFailed, true)
  assert.deepEqual(sessions.sessions, [session])
  const refreshed = sessions.refresh(session)
  assert.deepEqual(sessions.sessions, [session])
  await refreshed
  assert.deepEqual(sessions.sessions, [{ id: 'n', title: '核对时间表' }])
})
