import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ref } from 'vue'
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

test('尚未建好的对话切走仍可编辑，创建失败后同编号重试，迟到确认不清掉另一份输入', async () => {
  const creation = Promise.withResolvers()
  const delivery = Promise.withResolvers()
  const creates = [], reads = [], sent = []
  const chat = store({
    async createSession(id) {
      creates.push(id)
      if (creates.length === 1) return creation.promise
      return { id, title: '新对话' }
    },
    async getSession(id) {
      reads.push(id)
      if (id !== 'B') throw new Error('会话尚未创建')
      return { session: { id }, messages: [], runs: [] }
    },
    async sendMessage(sid, text, files, skills, permission, emit, id) {
      sent.push([sid, id, text, files[0].name, skills])
      await delivery.promise
      respond(sid, text, emit, id)
    },
  })

  const initial = chat.draftFor(null)
  Object.assign(initial, exampleDraft('首发'))
  const first = chat.sendDraft(initial)
  const sid = chat.sessionId
  const messageId = chat.outgoing[0].id
  chat.draftFor(sid).text = '第二条草稿'
  await chat.open('B')
  chat.draftFor('B').text = 'B 的问题'
  await chat.open(sid)
  assert.equal(chat.syncFailed, false)
  assert.equal(chat.draftFor(sid).text, '第二条草稿')
  creation.reject(new Error('offline'))
  await first
  chat.reset()
  chat.draftFor(null).text = '首页草稿'
  await chat.open(sid)
  assert.deepEqual(reads, ['B'])
  assert.equal(chat.outgoing[0].state, 'failed')
  const retry = chat.retry(chat.outgoing[0])
  await chat.open('B')
  delivery.resolve()
  await retry
  assert.deepEqual(creates, [sid, sid])
  assert.deepEqual(sent, [[sid, messageId, '首发', '评审.png', ['pdf']]])
  assert.equal(chat.sessionId, 'B')
  assert.equal(chat.draftFor('B').text, 'B 的问题')
  assert.equal(chat.draftFor(null).text, '首页草稿')
  assert.equal(chat.draftFor(sid).text, '第二条草稿')
})

for (const stage of ['创建会话', '读取附件']) {
  test(stage + '期间删除对话，旧异步操作结束后不再发送，其他草稿不变', async () => {
    const entered = Promise.withResolvers(), finish = Promise.withResolvers()
    const sent = []
    async function pause() {
      entered.resolve()
      await finish.promise
    }
    const chat = store({
      async createSession(id) {
        if (stage === '创建会话') await pause()
        return { id, title: '新对话' }
      },
      async sendMessage(sid, text, files, skills, permission, emit, id) {
        sent.push(text)
        respond(sid, text, emit, id)
      },
    })
    const draft = chat.draftFor(null)
    draft.text = '只属于待删除的会话'
    const file = new File(['A'], 'slow.txt')
    if (stage === '读取附件') file.arrayBuffer = async () => { await pause(); return new ArrayBuffer(1) }
    draft.files = [{ key: 'pending', file }]
    const sending = chat.sendDraft(draft)
    await entered.promise
    const sid = chat.sessionId
    chat.draftFor(sid).text = '后续输入'
    chat.reset()
    chat.draftFor(null).text = '另一份草稿'
    chat.forgetSession(sid)
    finish.resolve()
    await sending
    assert.deepEqual(sent, [])
    assert.equal(chat.sessionId, null)
    assert.equal(chat.draftFor(null).text, '另一份草稿')
    assert.deepEqual(chat.draftFor(sid), { text: '', files: [], skills: [] })
  })
}

test('最近对话可找回首发失败的草稿，服务端同 ID 的结果到达后只显示一行', async () => {
  const create = Promise.withResolvers()
  const recent = ref([{ id: 'A', title: '已有对话' }])
  const chat = store({
    async createSession(id) { await create.promise; return { id } },
  }, { useSessionsStore: () => ({ get sessions() { return recent.value }, refresh() {} }) })
  const draft = chat.draftFor(null)
  draft.text = '核对时间表'
  const sending = chat.sendDraft(draft)
  const sid = chat.sessionId
  const row = chat.recentSessions.find(item => item.id === sid)
  assert.equal(row.title, '核对时间表')
  assert.equal(chat.sessionLabel(sid), '创建中')
  chat.reset()
  chat.draftFor(null).text = '未发送的私人内容'
  create.reject(new Error('offline'))
  await sending
  assert.equal(chat.sessionLabel(sid), '待重试')
  assert.equal(chat.sessionLabel(null), '草稿')
  assert.equal(chat.sessionLabel('A'), '')
  assert.deepEqual(chat.recentSessions.map(item => item.title), ['核对时间表', '已有对话'])
  recent.value.push({ id: sid, title: '新对话' })
  assert.equal(chat.recentSessions.filter(item => item.id === sid).length, 1)
  chat.forgetSession(sid)
  assert.equal(chat.sessionLabel(sid), '')
  assert.equal(chat.sessionLabel(null), '草稿')
})

test('移除失败的首发副本后，不再显示原文，保留后续草稿和重新发送入口', async () => {
  const sessions = { sessions: [], refresh() {} }
  const chat = store({
    async createSession() { throw new Error('offline') },
  }, { useSessionsStore: () => sessions })
  await chat.send('已放弃的首条消息')
  const sid = chat.sessionId
  const followup = chat.draftFor(sid)
  followup.text = '尚未发出的新内容'
  chat.dismiss(chat.outgoing[0])
  assert.equal(chat.recentSessions[0].title, '新对话')
  assert.equal(chat.sessionLabel(sid), '草稿')
  assert.equal(followup.text, '尚未发出的新内容')
  await chat.sendDraft(followup)
  assert.equal(chat.recentSessions[0].title, '尚未发出的新内容')
  assert.equal(chat.outgoing.length, 1)
  assert.equal(chat.sessionId, sid)
  chat.dismiss(chat.outgoing[0])
  assert.deepEqual(chat.recentSessions, [])
})

test('只加附件、只选技能也标为草稿，迟到详情不会改变当前会话或误标其他行', async () => {
  const earlier = Promise.withResolvers()
  const chat = store({
    async getSession(id) {
      if (id === 'A') return earlier.promise
      return { session: { id }, runs: [], messages: [] }
    },
  })
  const a = chat.draftFor('A')
  a.files = exampleDraft('').files
  const loading = chat.open('A')
  await chat.open('B')
  const b = chat.draftFor('B')
  b.skills = exampleDraft('').skills
  earlier.resolve({ session: { id: 'A' }, runs: [], messages: [] })
  await loading
  assert.equal(chat.sessionId, 'B')
  assert.equal(chat.sessionLabel('A'), '草稿')
  assert.equal(chat.sessionLabel('B'), '草稿')
  assert.equal(chat.sessionLabel(null), '')
  b.skills = []
  assert.equal(chat.sessionLabel('B'), '')
  assert.equal(chat.draftFor('A').files[0].file.name, '评审.png')
  chat.forgetSession('A')
  assert.equal(chat.sessionLabel('A'), '')
})
