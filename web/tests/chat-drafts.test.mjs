import assert from 'node:assert/strict'
import { test } from 'node:test'
import { store } from './chat-harness.mjs'

function respond(sid, text, emit, id) {
  const run = { id: 'run-' + id, session_id: sid, status: 'running' }
  const user_message = { id: 'user-' + id, role: 'user', content: text, run_id: run.id, client_message_id: id, seq: 1 }
  emit({ event: 'run.started', data: { run, user_message } })
  emit({ event: 'run.finished', data: { ...run, status: 'completed' } })
}

function exampleDraft(text) {
  return {
    text,
    files: [{ key: 'img', file: new File(['example'], '评审.png', { type: 'image/png' }) }],
    skills: [{ name: 'pdf', title: 'PDF', description: '查看 PDF' }],
  }
}

test('首发立即分离已提交版本，路由切换前的后续输入只进入分配了编号的会话', async () => {
  const creation = Promise.withResolvers()
  const sent = []
  const chat = store({
    async createSession(id) { await creation.promise; return { id } },
    async sendMessage(sid, text, files, skills, permission, emit, id) {
      sent.push({ sid, text, files, skills })
      respond(sid, text, emit, id)
    },
  })
  const editing = chat.draftFor(null)
  Object.assign(editing, exampleDraft('核对日期'))
  const first = chat.sendDraft(editing)
  const sid = chat.sessionId
  assert.ok(sid)
  assert.deepEqual(editing, { text: '', files: [], skills: [] })

  // 首发刚分配 ID，原输入框还在处理同一轮键盘事件。
  editing.text = '还需要确认负责人'
  assert.equal(chat.draftFor(sid).text, '还需要确认负责人')
  chat.reset()
  assert.deepEqual(chat.draftFor(null), { text: '', files: [], skills: [] })
  chat.draftFor(null).text = '新的独立问题'
  creation.resolve()
  await first

  assert.deepEqual(sent, [{
    sid, text: '核对日期', skills: ['pdf'],
    files: [{ name: '评审.png', media_type: 'image/png', data_base64: 'ZXhhbXBsZQ==' }],
  }])
  assert.equal(chat.sessionId, null)
  assert.equal(chat.draftFor(null).text, '新的独立问题')
  assert.equal(chat.draftFor(sid).text, '还需要确认负责人')
})

test('切走后的旧输入框不能提交到新会话，重复提交空稿和重新执行都不会消耗下一份草稿', async () => {
  const sent = []
  const chat = store({
    async getSession(id) { return { session: { id }, messages: [], runs: [] } },
    async sendMessage(sid, text, files, skills, permission, emit, id) {
      sent.push([sid, text])
      respond(sid, text, emit, id)
    },
  })
  await chat.open('A')
  const a = chat.draftFor('A')
  a.text = '仅限 A'
  await chat.open('B')
  const b = chat.draftFor('B')
  b.text = '仅限 B'
  await chat.sendDraft(a)
  await chat.send('重新执行历史消息')
  assert.equal(b.text, '仅限 B')
  await Promise.all([chat.sendDraft(b), chat.sendDraft(b)])
  assert.deepEqual(sent, [['B', '重新执行历史消息'], ['B', '仅限 B']])
  assert.equal(a.text, '仅限 A')
})
