import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import ts from 'typescript'
import { store, withFetch } from './chat-harness.mjs'

const run = { id: 'r', session_id: 's', status: 'running' }
const failed = { ...run, status: 'failed', stop_reason: 'empty_response' }
const user = { id: 'u', role: 'user', run_id: run.id, seq: 1, content: '生成文件' }
const snapshot = (extra = {}) => ({
  session: { id: 's' }, runs: [failed], messages: [user], pending_confirmation: null,
  pending_inputs: [], write_receipts: [], ...extra,
})
const sse = (...events) => new Response(events.map(([event, data]) =>
  'event: ' + event + '\ndata: ' + JSON.stringify(data) + '\n\n').join(''),
{ headers: { 'Content-Type': 'text/event-stream' } })

test('同一运行复用工具编号时，重复审批只提交一次，过期后刷新并核对新步骤', async () => {
  const old = { run_id: run.id, tool_call_id: 'shared', step_id: 'a' }
  const current = { ...old, step_id: 'b' }
  const requests = [], errors = []
  const { api, ApiError } = withFetch(async (url, init) => {
    if (url.endsWith('/files')) return Response.json({ files: [] })
    if (url === '/api/sessions/s') return Response.json(snapshot({
      runs: [{ ...run, status: 'awaiting_confirmation' }], pending_confirmation: current,
    }))
    requests.push([url, JSON.parse(init.body)])
    if (requests.length === 1) return Response.json({ detail: '卡片已过期' }, { status: 409 })
    return sse(['run.resumed', { run }], ['run.finished', { ...run, status: 'completed' }])
  })
  const chat = store(api, { ApiError, toast: { error: msg => errors.push(msg) } })
  chat.sessionId = 's'
  chat.pending = old
  await Promise.all([chat.confirm('once', 'a'), chat.confirm('once', 'a')])
  assert.deepEqual(errors, ['卡片已过期'])
  assert.equal(chat.pending.step_id, 'b')
  assert.equal(chat.busy, false)
  await chat.confirm('once', 'a')
  await chat.confirm('reject', 'b')
  assert.deepEqual(requests, [
    ['/api/runs/r/confirm', { tool_call_id: 'shared', step_id: 'a', choice: 'once' }],
    ['/api/runs/r/confirm', { tool_call_id: 'shared', step_id: 'b', choice: 'reject' }],
  ])
  assert.equal(chat.pending, null)
  assert.equal(chat.runs[0].status, 'completed')
})

test('仅补答只发一次空请求，复用原运行并保留工具记录与待处理输入', async () => {
  const requests = []
  const tool = { id: 'a', role: 'assistant', run_id: run.id, content: '', tool_calls: [{ id: 'tool' }] }
  const answer = { id: 'b', role: 'assistant', run_id: run.id, content: '文件已写入。' }
  const done = { ...run, status: 'completed', stop_reason: 'answer_only' }
  const queued = { client_message_id: 'q', state: 'pending', session_id: 's' }
  const { api, ApiError } = withFetch(async (url, init) => {
    if (url.endsWith('/files')) return Response.json({ files: [] })
    if (url === '/api/sessions/s') return Response.json(snapshot({
      runs: [done], messages: [user, tool, answer], pending_inputs: [queued],
    }))
    requests.push([url, init.method, JSON.parse(init.body)])
    return sse(['run.resumed', { run }], ['message.completed', answer], ['run.finished', done])
  })
  const chat = store(api, { ApiError })
  chat.sessionId = 's'
  chat.messages = [user, tool]
  chat.runs = [failed]
  chat.pendingInputs = [queued]
  assert.equal(requests.length, 0)
  const first = chat.answerOnly('r')
  assert.equal(chat.busy, true)
  await chat.resolveInput(queued, 'continue')
  await chat.answerOnly('r')
  await first
  await chat.answerOnly('r')
  assert.deepEqual(requests, [['/api/runs/r/answer-only', 'POST', {}]])
  assert.deepEqual(chat.messages.map(m => m.id), ['u', 'a', 'b'])
  assert.deepEqual(chat.runs, [done])
  assert.deepEqual(chat.pendingInputs, [queued])
  assert.equal(chat.recovery, null)
})

test('仅最近一次允许的失败原因可补答，审批、发送、继续和核对状态期间都不发出请求', async () => {
  const attempts = []
  const chat = store({ async answerOnly(id) { attempts.push(id) } })
  chat.sessionId = 's'
  chat.messages = [user]
  for (const reason of ['empty_response', 'incomplete_response', 'stream_idle', 'run_timeout']) {
    chat.runs = [{ ...failed, stop_reason: reason }]
    assert.equal(chat.recovery.action, 'answer')
  }
  for (const patch of [{ stop_reason: 'answer_only_failed' }, { stop_reason: 'tool_call_conflict' },
    { status: 'completed', stop_reason: 'stream_idle' }, { status: 'cancelled' }]) {
    chat.runs = [{ ...failed, ...patch }]
    assert.equal(chat.recovery, null)
    await chat.answerOnly('r')
  }
  chat.runs = [failed, { ...failed, id: 'new' }]
  await chat.answerOnly('r')
  chat.runs = [failed]
  for (const [field, active] of Object.entries({ activeRunId: 'other', pending: {}, inputAction: 'pending',
    syncFailed: true, loading: true })) {
    const before = chat[field]
    chat[field] = active
    assert.equal(chat.recovery, null)
    await chat.answerOnly('r')
    chat[field] = before
  }
  const sending = chat.send('新要求', [{ arrayBuffer: async () => { throw new Error('offline') } }])
  await chat.answerOnly('r')
  await sending
  assert.equal(chat.recovery, null)
  assert.deepEqual(attempts, [])
})

test('补答途中断线只核对结果，补答已失败不能再试，也不重新执行', async () => {
  let attempts = 0
  const chat = store({
    async answerOnly(id, emit) {
      attempts++
      emit({ event: 'run.resumed', data: { run } })
      throw new TypeError('offline')
    },
    async getSession() { return snapshot({ runs: [{ ...failed, stop_reason: 'answer_only_failed' }] }) },
  })
  chat.sessionId = 's'
  chat.runs = [failed]
  await chat.answerOnly('r')
  await chat.answerOnly('r')
  assert.equal(attempts, 1)
  assert.equal(chat.runs[0].stop_reason, 'answer_only_failed')
  assert.equal(chat.recovery, null)
  assert.equal(chat.busy, false)
})

test('写入步骤以会话回执为准，五种状态均保留，旧回执不会覆盖新会话', async () => {
  const receipts = ['written', 'reused', 'changed', 'uncertain', 'not_written'].map((state, index) => ({
    state, step_id: String(index), run_id: run.id, path: 'out.txt',
  }))
  let finishLate
  let reads = 0
  const chat = store({
    async getSession(sid) {
      if (sid === 'new') return snapshot({ session: { id: sid }, runs: [], messages: [] })
      if (++reads === 2) return new Promise(resolve => { finishLate = resolve })
      return snapshot({ write_receipts: receipts })
    },
    async sendMessage(sid, text, files, skills, permission, emit) {
      emit({ event: 'run.started', data: { run, user_message: user } })
      emit({ event: text === 'write_file' ? 'step.completed' : 'step.started',
        data: { type: 'tool_call', name: text, status: 'ok', attributes: { 'valet.write': 'internal' } } })
      emit({ event: 'run.finished', data: failed })
    },
  })
  chat.sessionId = 's'
  await chat.send('write_file')
  assert.equal(reads, 1)
  assert.deepEqual(chat.writeReceipts, receipts)
  await chat.send('str_replace')
  assert.equal(reads, 2)
  assert.equal(chat.recovery, null)
  await chat.open('new')
  finishLate(snapshot({ write_receipts: receipts }))
  await new Promise(resolve => setImmediate(resolve))
  assert.deepEqual(chat.writeReceipts, [])
  assert.equal(chat.sessionId, 'new')
})

test('核对写入时放弃待处理消息，过期快照不会复活消息，也不会永久挡住补答', async () => {
  let retry, finishLate
  const pending = { client_message_id: 'q', session_id: 's', state: 'pending' }
  const receipt = { run_id: 'r', step_id: 'w', path: 'out.txt', state: 'uncertain' }
  const chat = store({
    async sendMessage(sid, text, files, skills, permission, emit) {
      emit({ event: 'run.started', data: { run, user_message: user } })
      emit({ event: 'step.started', data: { type: 'tool_call', name: 'write_file' } })
      emit({ event: 'run.finished', data: failed })
    },
    async discardInput() { return { ...pending, state: 'discarded' } },
    async getSession() {
      if (!finishLate) return new Promise(resolve => { finishLate = resolve })
      return snapshot({ write_receipts: [receipt] })
    },
  }, {
    window: {},
    setTimeout(fn) { retry = fn },
    clearTimeout() { retry = undefined },
  })
  chat.sessionId = 's'
  chat.pendingInputs = [pending]
  await chat.send('写入')
  await chat.resolveInput(pending, 'discard')
  finishLate(snapshot({ pending_inputs: [pending] }))
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(chat.pendingInputs.length, 0)
  retry()
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(retry, undefined)
  assert.deepEqual(chat.writeReceipts, [receipt])
  assert.equal(chat.recovery.action, 'answer')
})

test('空白或重复错误不显示回答和反馈，工具保留，重做需确认且不能重放多条输入', async () => {
  const view = await readFile(new URL('../src/views/ChatView.vue', import.meta.url), 'utf8')
  const fragment = view.slice(view.indexOf('function visibleAnswers('), view.indexOf('function isLive('))
  const code = ts.transpileModule(fragment, { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText
  const chat = store({})
  const triggered = []
  const { visibleAnswers, confirmingRun, rerun } = new Function('chat', 'ref', 'watch', 'submit',
    code + '\nreturn { visibleAnswers, confirmingRun, rerun }')(chat, value => ({ value }), () => {}, (...args) => triggered.push(args))
  const tool = { id: 'a', role: 'assistant', run_id: 'r', content: '  \n', tool_calls: [{ id: 'tool' }] }
  const error = { ...failed, stop_reason: 'error', error: '失败' }
  const assistant = [tool, { content: '失败' }, { content: '已完成第一步' }]
  assert.deepEqual(visibleAnswers({ run: error, assistant }), [assistant[2]])
  assert.equal(assistant[0].tool_calls[0].id, 'tool')
  chat.sessionId = 's'
  chat.runs = [error]
  chat.messages = [user, tool]
  assert.equal(chat.recovery.usedTools, true)
  rerun('r')
  assert.equal(triggered.length, 0)
  confirmingRun.value = 'r'
  rerun('r')
  rerun('r')
  assert.deepEqual(triggered, [[user.content, [], []]])
  chat.messages.push({ ...user, id: 'u2' })
  assert.equal(chat.recovery, null)
})
