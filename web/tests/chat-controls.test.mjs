import assert from 'node:assert/strict'
import { test } from 'node:test'
import { store } from './chat-harness.mjs'

const run = { id: 'r', session_id: 's', status: 'running' }
const card = { run_id: 'r', tool_call_id: 'write', step_id: 'step', action: 'write' }
const waiting = { ...run, status: 'awaiting_confirmation' }
const snapshot = (id, extra = {}) => ({
  session: { id, permission_mode: 'ask' }, messages: [], runs: [], pending_confirmation: null,
  pending_inputs: [], ...extra,
})

test('停止请求跨会话切换仍只发一次，以服务端终态解除停止中提示', async () => {
  let cancels = 0, status = 'running'
  const chat = store({
    async getSession(id) { return snapshot(id, { runs: id === 's' ? [{ ...run, status }] : [] }) },
    async cancelRun(id) { assert.equal(id, 'r'); cancels++; return { cancelled: true } },
  })
  await chat.open('s')
  await chat.cancel()
  assert.equal(chat.stopping, true)
  await chat.open('other')
  assert.equal(chat.stopping, false)
  await chat.open('s')
  await chat.cancel()
  assert.equal(cancels, 1)
  status = 'cancelled'
  chat.reset()
  await chat.open('s')
  assert.equal(chat.stopping, false)
  assert.equal(chat.recovery, null)
})

test('改发前仍可审批，收件后核对旧轮实际状态，不遗留等待确认或覆盖后续草稿', async () => {
  const next = { ...run, id: 'next' }
  const cancelled = { ...run, status: 'cancelled', stop_reason: 'superseded' }
  const chat = store({
    async getRun(id) { assert.equal(id, 'r'); return { run: cancelled, steps: [] } },
    async sendMessage(sid, text, files, skills, mode, emit, id, target) {
      assert.equal(target, null)
      emit({ event: 'run.started', data: { run: next, user_message: {
        id: 'u', role: 'user', run_id: next.id, client_message_id: id,
      } } })
      emit({ event: 'run.finished', data: { ...next, status: 'completed' } })
    },
  })
  chat.sessionId = 's'
  chat.runs = [waiting]
  chat.pending = card
  const draft = chat.draftFor('s')
  draft.text = '改发只读'
  assert.equal(chat.pending.step_id, 'step')
  const send = chat.sendDraft(draft)
  draft.text = '下一份'
  await send
  assert.equal(chat.pending, null)
  assert.equal(chat.runsById.r.stop_reason, 'superseded')
  assert.equal(chat.runsById.next.status, 'completed')
  assert.equal(draft.text, '下一份')
})

test('审批提交期间不抢先显示运行，切走再返回也不能重复批准', async () => {
  const gate = Promise.withResolvers()
  let count = 0
  const chat = store({
    async getSession(id) { return snapshot(id, id === 's' ? { pending_confirmation: card, runs: [waiting] } : {}) },
    async confirm(rid, tool, step, choice, emit) {
      count++
      assert.deepEqual([rid, tool, step, choice], ['r', 'write', 'step', 'once'])
      await gate.promise
      emit({ event: 'run.resumed', data: { run } })
      emit({ event: 'run.finished', data: { ...run, status: 'completed' } })
    },
  })
  await chat.open('s')
  const first = chat.confirm('once', 'step')
  assert.equal(chat.busy, false)
  assert.equal(chat.deciding, true)
  await chat.open('other')
  assert.equal(chat.deciding, false)
  await chat.open('s')
  const duplicate = chat.confirm('once', 'step')
  gate.resolve()
  await Promise.all([first, duplicate])
  assert.equal(count, 1)
  assert.equal(chat.pending, null)
  assert.equal(chat.deciding, false)
})

test('只允许恢复当前收件箱里仍待处理的输入，失效卡片不能重复提交', async () => {
  const prior = { session_id: 's', client_message_id: 'q', state: 'pending', run_id: 'r' }
  let discarded = 0
  const chat = store({
    async discardInput() { discarded++; return { ...prior, state: 'discarded' } },
  })
  chat.sessionId = 's'
  chat.pendingInputs = [prior]
  await chat.resolveInput(prior, 'discard')
  await chat.resolveInput(prior, 'discard')
  assert.equal(discarded, 1)
  assert.deepEqual(chat.pendingInputs, [])
})

test('回到正在放弃输入的会话，重复点击仍只提交一次', async () => {
  const gate = Promise.withResolvers()
  const prior = { session_id: 's', client_message_id: 'q', state: 'pending', run_id: 'r' }
  let count = 0
  const chat = store({
    async getSession(id) { return snapshot(id, { pending_inputs: id === 's' ? [prior] : [] }) },
    async discardInput() { count++; await gate.promise; return { ...prior, state: 'discarded' } },
  })
  await chat.open('s')
  const first = chat.resolveInput(prior, 'discard')
  await chat.open('other')
  assert.equal(chat.inputAction, null)
  await chat.open('s')
  const second = chat.resolveInput(prior, 'discard')
  gate.resolve()
  await Promise.all([first, second])
  assert.equal(count, 1)
  assert.equal(chat.inputAction, null)
  assert.equal(chat.pendingInputs.length, 0)
})
