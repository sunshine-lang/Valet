import assert from 'node:assert/strict'
import { test } from 'node:test'
import * as edit from '../src/lib/composerState.ts'
import { store, withFetch } from './chat-harness.mjs'

test('斜杠仅替换独立的末尾指令，不吞正文、网址或路径', () => {
  assert.deepEqual(edit.skillCommand('检查一下\n /pdf'), { before: '检查一下\n ', query: 'pdf' })
  assert.deepEqual(edit.skillCommand('/'), { before: '', query: '' })
  for (const text of ['https://test/a', '/tmp/path', '打开文件', '/pdf 其他内容']) {
    assert.equal(edit.skillCommand(text), null)
  }
})

test('按字符检查正文和技能上限，保留合法的附件或技能单独发送', () => {
  const skills = Array.from({ length: 9 }, (_, i) => ({ name: String(i), title: '工具' + i }))
  const check = (text, chosen, catalog = skills) => edit.draftIssue(text, [], chosen, catalog, false)
  assert.equal(check('🌏'.repeat(8000), []), '')
  assert.match(check('🌏'.repeat(8001), []), /8000/)
  assert.equal(check('', skills.slice(0,8)), '')
  assert.match(check('', skills), /8/)
  assert.match(check('', [skills[0]], []), /工具0/)
  assert.equal(edit.draftIssue('', [{ file: new File(['ok'], 'ok.md') }], [], [], false), '')
})

test('文件逐项验证数量、空内容、超长名称、体积和图片能力', () => {
  const file = new File(['x'], 'a.md')
  assert.match(edit.fileIssue(file, 4, false), /4/)
  assert.match(edit.fileIssue(new File([], 'empty'), 0, true), /空/)
  assert.match(edit.fileIssue(new File(['x'], 'a'.repeat(201)), 0, true), /200/)
  assert.match(edit.fileIssue({ ...file, name: 'big', size: 8388609 }, 0, true), /8/)
  assert.match(edit.fileIssue(new File(['a'], 'a.png'), 0, false), /图片/)
  assert.equal(edit.fileIssue(file, 3, false), '')
})

test('查询回执必须匹配会话、消息和有效收件状态，否则保留原条目且不发送第二条', async () => {
  for (const mismatch of [{ session_id: 'x' }, { client_message_id: 'x' }, { accepted: false }, { run_id: null }]) {
    let sent = 0
    const chat = store({
      async sendMessage() { sent++; throw new TypeError('lost') },
      async getInput(sid, id) {
        return { accepted: true, session_id: sid, client_message_id: id, run_id: 'r', state: 'pending', ...mismatch }
      },
    })
    chat.sessionId = 's'
    await chat.send('第一条')
    await chat.send('第二条')
    assert.deepEqual(chat.outgoing.map(i => i.state), ['unknown', 'waiting'])
    await chat.retry(chat.outgoing[0])
    assert.equal(sent, 1)
    assert.deepEqual(chat.pendingInputs, [])
  }
})

test('重试复用已提交的附件字节与技能，连续点击仅提交一次', async () => {
  const payloads = []
  let reads = 0
  const transport = withFetch(async (url, init) => {
    if (url.includes('/inputs/')) return new Response('', { status: 404 })
    payloads.push(JSON.parse(init.body))
    throw new TypeError('lost')
  })
  const chat = store(transport.api, { ApiError: transport.ApiError })
  chat.sessionId = 's'
  const files = [{ name: 'a.md', type: 'text/plain', async arrayBuffer() { return Uint8Array.of(++reads).buffer } }]
  const skills = ['pdf']
  await chat.send('第一版', files, skills)
  skills.push('new')
  files.length = 0
  const item = chat.outgoing[0]
  await Promise.all([chat.retry(item), chat.retry(item)])
  assert.equal(payloads.length, 2)
  assert.deepEqual(payloads[1], payloads[0])
  assert.equal(item.files.length, 1)
  assert.equal(reads, 1)
})

test('服务响应超时先查收件记录，核对期间不允许重复提交', async () => {
  const methods = []
  const transport = withFetch(async (url, init) => {
    methods.push(init?.method ?? 'GET')
    return new Response('', { status: 408 })
  })
  const chat = store(transport.api, { ApiError: transport.ApiError })
  chat.sessionId = 's'
  await chat.send('按原编号查询')
  await chat.retry(chat.outgoing[0])
  assert.deepEqual(methods, ['POST', 'GET', 'GET'])
  assert.equal(chat.outgoing[0].state, 'unknown')
})
