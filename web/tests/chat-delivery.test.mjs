import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { createPinia, setActivePinia } from 'pinia'
import { computed, effectScope, nextTick, ref } from 'vue'
import ts from 'typescript'
import { useDraftPreviews } from '../src/composables/useDraftPreviews.ts'
import { loadStore, source } from './chat-harness.mjs'

const defer = () => {
  let resolve
  const promise = new Promise(done => { resolve = done })
  return { promise, resolve }
}
const run = { id: 'r', session_id: 's', status: 'running' }
const user = { id: 'u', run_id: run.id, seq: 1, role: 'user', content: '问候' }
const receipt = (id, state = 'pending', extra = {}) => ({
  client_message_id: id, session_id: 's', run_id: run.id, accepted: true, state,
  content: '改成两行', attachments: [], skill_names: [], queued: state === 'pending', ...extra,
})
const detail = (extra = {}) => ({
  session: { id: 's' }, messages: [], runs: [], pending_inputs: [], pending_confirmation: null, ...extra,
})
function store(api, extra = {}) {
  setActivePinia(createPinia())
  return loadStore(source, undefined, {
    api: { async listFiles() { return { files: [] } }, ...api },
    useSessionsStore: () => ({ refresh() {}, refreshUsage() {} }),
    useTraceStore: () => ({ upsertRun() {}, upsertStep() {} }),
    ...extra,
  })()
}

// 只替换网络，实际解析项目的 JSON 回执和 SSE。
const transport = await readFile(new URL('../src/lib/api.ts', import.meta.url), 'utf8')
const compiled = ts.transpileModule(transport, { compilerOptions: {
  target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext,
} }).outputText.replace(/^export /gm, '')
const withFetch = (fetch) => new Function('fetch', compiled + '\nreturn {api, ApiError}')(fetch)

test('首条回执丢失先查询，查无记录再用同一编号、原附件、技能和权限重试', async () => {
  const requests = []
  const transport = withFetch(async (url, init) => {
    if (url.endsWith('/files')) return Response.json({ files: [] })
    requests.push([url, init?.body && JSON.parse(init.body)])
    if (requests.length === 1) throw new TypeError('offline')
    if (requests.length === 2) return Response.json({ detail: '未收到' }, { status: 404 })
    return new Response('event: run.started\ndata: ' + JSON.stringify({ run, user_message: user }) +
      '\n\nevent: run.finished\ndata: ' + JSON.stringify({ ...run, status: 'completed' }) + '\n\n',
      { headers: { 'Content-Type': 'text/event-stream' } })
  })
  const chat = store(transport.api, { ApiError: transport.ApiError })
  chat.sessionId = 's'
  chat.permissionMode = 'ask'
  await chat.send('带附件', [new File(['A'], 'input.txt')], ['write-output'])
  const item = chat.outgoing[0]
  assert.equal(item.state, 'failed')
  assert.equal(item.text, '带附件')
  assert.equal(item.files[0].name, 'input.txt')
  assert.equal(requests[1][0], '/api/sessions/s/inputs/' + item.id)
  chat.permissionMode = 'full'
  await chat.retry(item)
  assert.deepEqual(requests[0], requests[2])
  assert.equal(requests[2][1].attachments[0].data_base64, 'QQ==')
  assert.deepEqual(requests[2][1].skills, ['write-output'])
  assert.equal(requests[2][1].permission_mode, 'ask')
  assert.equal(chat.outgoing.length, 0)
  assert.equal(chat.messages.length, 1)
})

test('回执丢失但服务端已收到，只恢复既有消息和运行', async () => {
  let sent = 0
  let refreshed = 0
  const chat = store({
    async sendMessage() { sent++; throw new TypeError('offline') },
    async getInput(sid, id) { return receipt(id, 'submitted', { user_message: user }) },
    async getSession() { return detail({ runs: [run], messages: [user] }) },
  }, { useSessionsStore: () => ({ refresh() { refreshed++ } }) })
  chat.sessionId = 's'
  await chat.send('问候')
  assert.equal(sent, 1)
  assert.equal(refreshed, 1)
  assert.equal(chat.outgoing.length, 0)
  assert.equal(chat.activeRunId, run.id)
  assert.deepEqual(chat.messages.map(m => m.id), ['u'])
})

test('新对话首条附件编码较慢时，按点击顺序提交，只等收件确认，不等整轮结束', async () => {
  const reading = defer(), file = defer(), started = defer(), end = defer(), queued = defer()
  const sessions = [], sends = []
  let ack
  const chat = store({
    async createSession(id) { sessions.push(id); return { id } },
    async sendMessage(sid, text, files, skills, permission, emit, id, target) {
      sends.push({ sid, text, id, target })
      if (sends.length === 1) {
        ack = () => emit({ event: 'run.started', data: { run: { ...run, session_id: sid }, user_message: user } })
        started.resolve()
        await end.promise
        const m = { id: 'u2', role: 'user', run_id: run.id, seq: 2, client_message_id: sends[1].id }
        emit({ event: 'message.completed', data: m })
        emit({ event: 'message.completed', data: m })
        emit({ event: 'run.finished', data: { ...run, session_id: sid, status: 'completed' } })
      } else {
        emit({ event: 'input.received', data: receipt(id, 'pending', { session_id: sid }) })
        queued.resolve()
      }
    },
  })
  const first = chat.send('第一条', [{ name: 'x', arrayBuffer() { reading.resolve(); return file.promise } }])
  const second = chat.send('第二条')
  await reading.promise
  assert.deepEqual(sessions, [chat.sessionId])
  assert.deepEqual(sends, [])
  file.resolve(new Uint8Array([65]).buffer)
  await started.promise
  assert.equal(sends.length, 1)
  ack()
  await queued.promise
  assert.deepEqual(sends.map(s => s.text), ['第一条', '第二条'])
  assert.equal(sends[0].sid, sends[1].sid)
  assert.notEqual(sends[0].id, sends[1].id)
  assert.equal(sends[1].target, run.id)
  assert.equal(chat.pendingInputs.length, 1)
  assert.equal(chat.messages.length, 1)
  assert.equal(chat.activeRunId, run.id)
  end.resolve()
  await Promise.all([first, second])
  assert.equal(chat.busy, false)
  assert.equal(chat.pendingInputs.length, 0)
  assert.deepEqual(chat.messages.map(m => m.id), ['u', 'u2'])
})

test('活动会话恢复后，插话收到 JSON 回执并独立显示，用户取消不自动执行', async () => {
  const inputs = []
  const transport = withFetch(async (url, init) => {
    if (url.endsWith('/files')) return Response.json({ files: [] })
    if (url.endsWith('/messages')) {
      const body = JSON.parse(init.body)
      assert.equal(body.target_run_id, run.id)
      inputs.push(receipt(body.client_message_id))
      return Response.json(inputs.at(-1))
    }
    return Response.json(detail({ messages: [user], runs: [run], pending_inputs: inputs }))
  })
  const chat = store(transport.api, { ApiError: transport.ApiError })
  await chat.open('s')
  assert.equal(chat.busy, true)
  await chat.send('改成两行')
  await chat.send('改成两行')
  assert.equal(new Set(chat.pendingInputs.map(m => m.client_message_id)).size, 2)
  assert.equal(chat.messages.length, 1)
  assert.equal(chat.busy, true)
})

test('过期的同会话快照不能覆盖实时到达的用户消息', async () => {
  const slowRequest = defer()
  const chat = store({
    async getSession() { return slowRequest.promise },
    async sendMessage(sid, text, files, skills, permission, emit) {
      emit({ event: 'run.started', data: { run, user_message: user } })
      slowRequest.resolve(detail())
      emit({ event: 'run.finished', data: { ...run, status: 'completed' } })
    },
  })
  const opening = chat.open('s')
  await chat.send('问候')
  await opening
  assert.deepEqual(chat.messages.map(m => m.id), ['u'])
})

test('重启后待处理输入不会自行执行，继续或放弃只影响所选项', async () => {
  const actions = []
  const pending_inputs = [receipt('keep'),receipt('drop')]
  const chat = store({
    async getSession() { return detail({ pending_inputs }) },
    async discardInput(sid, id) { actions.push(['discard', sid, id]); return receipt(id, 'discarded') },
    async continueInput(sid, id, emit) {
      actions.push(['continue', sid, id])
      emit({ event: 'run.started', data: { run, user_message: { ...user, client_message_id: id } } })
      emit({ event: 'run.finished', data: { ...run, status: 'completed' } })
    },
  })
  await chat.open('s')
  assert.deepEqual(actions, [])
  await chat.resolveInput(chat.pendingInputs[1], 'discard')
  assert.deepEqual(chat.pendingInputs.map(r => r.client_message_id), ['keep'])
  await chat.resolveInput(chat.pendingInputs[0], 'continue')
  assert.deepEqual(actions, [['discard', 's', 'drop'], ['continue', 's', 'keep']])
  assert.equal(chat.pendingInputs.length, 0)
  assert.equal(chat.messages.length, 1)
})

test('一个运行中包含多条用户要求，只显示一个运行组', async () => {
  const view = await readFile(new URL('../src/views/ChatView.vue', import.meta.url), 'utf8')
  const fragment = view.slice(view.indexOf('const groups = computed<RunGroup[]>'), view.indexOf('const latestRunId ='))
  const code = ts.transpileModule(fragment, { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText
  const chat = {
    messages: [user, { ...user, id: 'u2' }, { id: 'answer', role: 'assistant', run_id: run.id }],
    runsById: { r: run },
  }
  const groups = new Function('computed','chat',code + '\nreturn groups;')(computed,chat).value
  assert.equal(groups.length, 1)
  assert.deepEqual(groups[0].users.map(r => r.id), ['u', 'u2'])
  assert.equal(groups[0].assistant.length, 1)
})

test('插话已经成为正式消息后才收到排队回执，不会再次出现待处理卡片', async () => {
  const end = defer(), ready = defer(), posted = defer(), delayed = defer()
  let original, secondId
  const chat = store({
    async sendMessage(sid, text, files, skills, permission, emit, id) {
      if (text === '问候') {
        original = emit
        emit({ event: 'run.started', data: { run, user_message: user } })
        ready.resolve()
        await end.promise
        emit({ event: 'run.finished', data: { ...run, status: 'completed' } })
      } else {
        secondId = id
        posted.resolve()
        await delayed.promise
        emit({ event: 'input.received', data: receipt(id) })
      }
    },
  })
  chat.sessionId = 's'
  const first = chat.send('问候')
  await ready.promise
  const second = chat.send('改成两行')
  await posted.promise
  original({ event: 'message.completed', data: { ...user, id: 'u2', client_message_id: secondId } })
  assert.equal(chat.outgoing.length, 0)
  delayed.resolve()
  await second
  assert.equal(chat.pendingInputs.length, 0)
  assert.deepEqual(chat.messages.map(m => m.id), ['u','u2'])
  end.resolve()
  await first
})

test('首次建会话失败重试仍用原会话编号，收件状态未知时不擅自重发', async () => {
  const creates = [], submissions = []
  let checks = 0
  const chat = store({
    async createSession(id) {
      creates.push(id)
      if (creates.length === 1) throw new TypeError('lost session response')
      return { id }
    },
    async sendMessage(sid, text, files, skills, permission, emit, id) {
      submissions.push(id)
      throw new TypeError('lost send response')
    },
    async getInput(sid, id) {
      if (++checks === 1) throw new TypeError('offline')
      return receipt(id)
    },
    async getSession() { return detail({ runs: [run], pending_inputs: [receipt(submissions[0])] }) },
  })
  await chat.send('保留原稿')
  const item = chat.outgoing[0]
  assert.equal(item.state, 'failed')
  await chat.retry(item)
  assert.deepEqual(creates, [chat.sessionId, chat.sessionId])
  assert.equal(item.state, 'unknown')
  await chat.retry(item)
  assert.deepEqual(submissions, [item.id])
  assert.equal(chat.outgoing.length, 0)
  assert.equal(chat.pendingInputs.length, 1)
})

test('JSON 返回已收件的首发时合并历史，不增加气泡或启动第二次运行', async () => {
  let saved
  const transport = withFetch(async (url, init) => {
    if (url.endsWith('/files')) return Response.json({ files: [] })
    if (url.endsWith('/messages')) {
      const id = JSON.parse(init.body).client_message_id
      saved = { ...user, client_message_id: id }
      return Response.json(receipt(id, 'submitted', { message_id: saved.id, user_message: saved }))
    }
    return Response.json(detail({ messages: [saved], runs: [{...run, status:'completed'}] }))
  })
  const chat = store(transport.api, { ApiError: transport.ApiError })
  chat.sessionId = 's'
  await chat.send('问候')
  assert.equal(chat.busy, false)
  assert.equal(chat.messages.length, 1)
  assert.equal(chat.runs.length, 1)
  assert.equal(chat.outgoing.length, 0)
})

test('切回运行中会话时，历史和等待期间收到的回复都保留', async () => {
  const streaming = defer(), earlier = defer(), finish = defer()
  const chat = store({
    async getSession(sid) { return sid === 's' ? earlier.promise : detail() },
    async sendMessage(sid, text, files, skills, permission, emit) {
      emit({ event: 'run.started', data: { run, user_message: user } })
      streaming.resolve()
      await finish.promise
      emit({ event: 'message.completed', data: { id: 'reply', run_id: run.id, role: 'assistant' } })
      emit({ event: 'run.finished', data: { ...run, status: 'completed' } })
    },
  })
  chat.sessionId = 's'
  const sending = chat.send('问候')
  await streaming.promise
  await chat.open('other')
  const reopening = chat.open('s')
  finish.resolve()
  await sending
  earlier.resolve(detail({ messages: [user], runs: [run] }))
  await reopening
  assert.deepEqual(chat.messages.map(m => m.id), ['u', 'reply'])
  assert.equal(chat.busy, false)
  assert.equal(chat.runs[0].status, 'completed')
})

test('新对话不继承旧运行，来回切换保留各自的文字、附件和技能，删除只清理对应草稿', async () => {
  const chat = store({ async getSession() { return detail() } })
  await chat.open('A')
  const file = new File(['A'], '评审.md')
  const skill = { name: 'pdf', title: 'PDF', description: '读取 PDF' }
  const a = chat.draftFor('A')
  a.text = '暂时不要改代码'
  a.files = [{ key: 'one', file }]
  a.skills = [skill]
  chat.activeRunId = 'old'
  chat.reset()
  assert.equal(chat.sessionId, null)
  assert.equal(chat.busy, false)
  const empty = { text: '', files: [], skills: [] }
  assert.deepEqual(chat.draftFor(null), empty)
  chat.draftFor(null).text = '新对话'
  await chat.open('A')
  assert.equal(chat.draftFor('A').text, '暂时不要改代码')
  assert.equal(chat.draftFor('A').files[0].file, file)
  assert.deepEqual(chat.draftFor('A').skills, [skill])
  await chat.open('B')
  assert.deepEqual(chat.draftFor('B'), empty)
  chat.draftFor('B').text = '仅限 B'
  chat.forgetSession('A')
  assert.deepEqual(chat.draftFor('A'), empty)
  assert.equal(chat.draftFor('B').text, '仅限 B')
  assert.equal(chat.draftFor(null).text, '新对话')
})

test('卸载输入框释放图片预览，恢复后重新生成，移除附件也释放预览', async () => {
  const image = new File(['image'], 'preview.png', { type: 'image/png' })
  const files = ref([{ key: 'a', file: image }, { key: 'b', file: new File(['B'], '评审.md') }])
  const first = effectScope()
  const previews = first.run(() => useDraftPreviews(files))
  assert.equal(previews.value.size, 1)
  const old = previews.value.get('a')
  assert.equal(await (await fetch(old)).text(), 'image')
  first.stop()
  await assert.rejects(fetch(old), TypeError)
  assert.equal(files.value[0].file, image)
  const second = effectScope()
  const restored = second.run(() => useDraftPreviews(files))
  const current = restored.value.get('a')
  assert.notEqual(current, old)
  assert.equal(await (await fetch(current)).text(), 'image')
  files.value = []
  await nextTick()
  await assert.rejects(fetch(current), TypeError)
  second.stop()
})

test('首次加载失败后同一会话可重开', async () => {
  let reads = 0
  const chat = store({
    async getSession() {
      if (!reads++) throw new TypeError('offline')
      return detail({ messages: [user] })
    },
  })
  await chat.open('s')
  assert.equal(chat.syncFailed, true)
  await chat.open('s')
  await chat.open('s')
  assert.equal(reads, 2)
  assert.equal(chat.syncFailed, false)
  assert.equal(chat.messages[0].id, 'u')
})

test('已提交的回执查得到但会话详情暂时离线时，恢复轮询直至拿到结果，不重复发送', async () => {
  let sends = 0, reads = 0, retry
  const chat = store({
    async sendMessage() { sends++; throw new TypeError('lost receipt') },
    async getInput(sid, id) { return receipt(id, 'submitted', { user_message: user }) },
    async getSession() {
      if (!reads++) throw new TypeError('offline')
      if (reads === 2) return detail({ runs: [run], messages: [user] })
      return detail({ runs: [{ ...run, status: 'completed' }], messages: [user, { id: 'reply' }] })
    },
  }, {
    window: {},
    setTimeout(fn) { retry = fn },
    clearTimeout() { retry = undefined },
  })
  chat.sessionId = 's'
  await chat.send('问候')
  assert.equal(chat.syncFailed, true)
  assert.equal(chat.outgoing.length, 0)
  retry()
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(chat.activeRunId, 'r')
  retry()
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(chat.syncFailed, false)
  assert.equal(chat.busy, false)
  assert.equal(retry, undefined)
  assert.equal(sends, 1)
  assert.deepEqual(chat.messages.map(m => m.id), ['u', 'reply'])
})

test('附件编码期间审批和继续不能越过待发消息，输入确认后才允许继续', async () => {
  const encoding = defer(), requests = []
  const prior = receipt('prior')
  const chat = store({
    async continueInput(sid, id, emit) {
      requests.push('continue')
      emit({event: 'run.started', data: {run, user_message: {...user, client_message_id: id}}})
      emit({event: 'run.finished', data: {...run, status: 'completed'}})
    },
    async confirm() { requests.push('confirm') },
    async sendMessage(sid, text, files, skills, permission, emit) {
      requests.push('send')
      emit({ event: 'run.started', data: { run, user_message: user } })
      emit({ event: 'run.finished', data: { ...run, status: 'completed' } })
    },
    async getSession() { return detail({pending_inputs:[prior]}) },
  })
  chat.sessionId = 's'
  const submitted = chat.send('改口', [{ name: 'a.txt', arrayBuffer: () => encoding.promise }])
  await chat.resolveInput(prior, 'continue')
  chat.pending = {run_id:'prev'}
  await chat.confirm('once')
  assert.deepEqual(requests, [])
  encoding.resolve(new Uint8Array([65]).buffer)
  await submitted
  await chat.resolveInput(prior, 'continue')
  assert.deepEqual(requests, ['send', 'continue'])
})

test('取消连点只发一次，收到终态后重新核对待处理状态', async () => {
  const started = defer(), finish = defer()
  let cancels = 0, reads = 0, lists = 0
  const chat = store({
    async sendMessage(sid, text, files, skills, permission, emit) {
      emit({ event: 'run.started', data: { run, user_message: user } })
      started.resolve()
      await finish.promise
      emit({ event: 'run.finished', data: { ...run, status: 'cancelled' } })
    },
    async cancelRun() { cancels++; return {cancelled: true} },
    async getSession() {
      reads++
      return detail({pending_inputs: [receipt('late','pending',{awaiting_response:true})]})
    },
    async listFiles() { lists++; return {files:[]} },
  })
  chat.sessionId = 's'
  const job = chat.send('准备取消')
  await started.promise
  chat.pendingInputs = [receipt('late')]
  await Promise.all([chat.cancel(), chat.cancel()])
  finish.resolve()
  await job
  assert.equal(cancels, 1)
  assert.equal(reads, 1)
  assert.equal(lists, 1)
  assert.equal(chat.pendingInputs[0].awaiting_response, true)
})

test('权限选择跟随会话，临时对话独立，切换和删除不会串用', async () => {
  const chat = store({
    async getSession(id) {
      return detail({ session: { id, permission_mode: id === 'A' ? 'ask' : 'assist' } })
    },
  })
  chat.permissionMode = 'ask'
  await chat.open('A')
  assert.equal(chat.permissionMode, 'ask')
  await chat.open('B')
  assert.equal(chat.permissionMode, 'assist')
  chat.permissionMode = 'full'
  await chat.open('A')
  assert.equal(chat.permissionMode, 'ask')
  chat.reset()
  assert.equal(chat.permissionMode, 'ask')
  await chat.open('B')
  assert.equal(chat.permissionMode, 'full')
  chat.forgetSession('B')
  await chat.open('B')
  assert.equal(chat.permissionMode, 'assist')
})

test('首发沿用临时选择，切到新对话重置权限，旧回执不能影响新选择', async () => {
  const created = defer()
  const sent = []
  const chat = store({
    async createSession(id) { await created.promise; return { id } },
    async sendMessage(id, text, files, skills, mode, emit) {
      sent.push([id, mode])
      const running = { ...run, session_id: id }
      emit({ event: 'run.started', data: { run: running, user_message: user } })
      emit({ event: 'run.finished', data: { ...running, status: 'completed' } })
    },
    async getSession(id) {
      return detail({ session: { id, permission_mode: 'full' } })
    },
  })
  chat.permissionMode = 'full'
  const first = chat.send('首发')
  const firstId = chat.sessionId
  assert.equal(chat.permissionMode, 'full')
  chat.reset()
  assert.equal(chat.permissionMode, 'assist')
  chat.permissionMode = 'ask'
  created.resolve()
  await first
  assert.deepEqual(sent, [[firstId, 'full']])
  assert.equal(chat.permissionMode, 'ask')
  await chat.open(firstId)
  assert.equal(chat.permissionMode, 'full')
})

test('活动轮只能收紧权限，保留模型快照，下一轮可重新选择', async () => {
  const snapshot = { provider: 'custom', model: 'first-model', thinking_effort: 'low' }
  const started = defer(), finish = defer(), permissions = []
  const chat = store({
    async sendMessage(sid, text, files, skills, mode, emit, id, target) {
      permissions.push([mode, target])
      if (target) {
        emit({ event: 'input.received', data: receipt(id, 'submitted', {
          user_message: { ...user, id: 'u2', seq: 2, client_message_id: id },
        }) })
        return
      }
      emit({ event: 'run.started', data: { run: { ...run, config_snapshot: snapshot }, user_message: user } })
      started.resolve()
      await finish.promise
      emit({ event: 'run.finished', data: { ...run, status: 'completed', config_snapshot: null } })
    },
  })
  chat.sessionId = 's'
  const first = chat.send('进行中')
  await started.promise
  assert.equal(chat.permissionLimit, 'assist')
  chat.permissionMode = 'full'
  assert.equal(chat.permissionMode, 'assist')
  chat.permissionMode = 'ask'
  await chat.send('更严格')
  assert.deepEqual(permissions, [['assist', null], ['ask', run.id]])
  assert.equal(chat.permissionLimit, 'ask')
  finish.resolve()
  await first
  assert.deepEqual(chat.runsById[run.id].config_snapshot, snapshot)
  assert.equal(chat.permissionMode, 'ask')
  assert.equal(chat.permissionLimit, 'full')
  chat.permissionMode = 'full'
  assert.equal(chat.permissionMode, 'full')
})

test('恢复已收输入后按服务端实际权限更新，下一条不会自动恢复高权限', async () => {
  const prior = receipt('prior')
  let resumed = false
  const chat = store({
    async getSession(id) {
      return detail({ session: { id, permission_mode: resumed ? 'ask' : 'full' } })
    },
    async continueInput(sid, id, emit) {
      resumed = true
      emit({ event: 'run.started', data: { run, user_message: { ...user, client_message_id: id } } })
      emit({ event: 'run.finished', data: { ...run, status: 'completed' } })
    },
  })
  await chat.open('s')
  assert.equal(chat.permissionMode, 'full')
  await chat.resolveInput(prior, 'continue')
  assert.equal(chat.permissionMode, 'ask')
  assert.equal(chat.messages[0].id, user.id)
})

test('恢复时迟到的权限响应不能覆盖其他会话或正在编辑的选择', async () => {
  const waiting = defer(), late = defer()
  let first = true
  const chat = store({
    async getSession(id) {
      if (id === 's' && first) {
        first = false
        waiting.resolve()
        return late.promise
      }
      return detail({ session: { id, permission_mode: id === 's' ? 'ask' : 'assist' } })
    },
    async continueInput(sid, id, emit) {
      emit({ event: 'run.started', data: { run, user_message: { ...user, client_message_id: id } } })
      emit({ event: 'run.finished', data: { ...run, status: 'completed' } })
    },
  })
  chat.sessionId = 's'
  chat.permissionMode = 'full'
  const resuming = chat.resolveInput(receipt('prior'), 'continue')
  await waiting.promise
  await chat.open('B')
  chat.permissionMode = 'ask'
  late.resolve(detail({ session: { id: 's', permission_mode: 'full' } }))
  await resuming
  assert.equal(chat.sessionId, 'B')
  assert.equal(chat.sessionPermission, 'assist')
  assert.equal(chat.permissionMode, 'ask')
  await chat.open('s')
  assert.equal(chat.permissionMode, 'ask')
})

test('恢复时未能确认权限会等待重新同步，不静默沿用临时的完全访问权限', async () => {
  let checks = 0
  const chat = store({
    async getSession(id) {
      if (!checks++) throw new TypeError('offline')
      return detail({ session: { id, permission_mode: 'ask' } })
    },
    async continueInput(sid, id, emit) {
      emit({ event: 'run.started', data: { run, user_message: { ...user, client_message_id: id } } })
      emit({ event: 'run.finished', data: { ...run, status: 'completed' } })
    },
  })
  chat.sessionId = 's'
  chat.permissionMode = 'full'
  await chat.resolveInput(receipt('prior'), 'continue')
  assert.equal(chat.syncFailed, true)
  await chat.open('s')
  assert.equal(chat.syncFailed, false)
  assert.equal(chat.permissionMode, 'ask')
})

test('切回会话时收件确认先到，随后加载的旧详情不能恢复更高权限', async () => {
  const stale = defer(), sendNow = defer(), acknowledged = defer(), finish = defer()
  const sent = []
  let seen = false
  const chat = store({
    async getSession(id) {
      if (id === 's' && seen) return stale.promise
      if (id === 's') seen = true
      return detail({ session: { id, permission_mode: 'full' } })
    },
    async sendMessage(sid, text, files, skills, permission, emit, id) {
      sent.push(permission)
      await sendNow.promise
      emit({ event: 'run.started', data: { run, user_message: { ...user, client_message_id: id } } })
      acknowledged.resolve()
      await finish.promise
      emit({ event: 'run.finished', data: { ...run, status: 'completed' } })
    },
  })
  await chat.open('s')
  chat.permissionMode = 'ask'
  const sending = chat.send('仅按询问模式执行')
  await chat.open('other')
  const reopening = chat.open('s')
  sendNow.resolve()
  await acknowledged.promise
  stale.resolve(detail({ session: { id: 's', permission_mode: 'full' } }))
  await reopening
  assert.equal(chat.permissionLimit, 'ask')
  assert.equal(chat.permissionMode, 'ask')
  assert.deepEqual(chat.messages.map(message => message.id), [user.id])
  finish.resolve()
  await sending
  await chat.send('下一轮')
  assert.deepEqual(sent, ['ask', 'ask'])
})

test('历史消息已确认收件而会话权限字段仍旧时，不能放宽已发送的限制', async () => {
  const submitted = defer(), failed = defer()
  let id
  const chat = store({
    async sendMessage(sid, text, files, skills, mode, emit, clientId) {
      id = clientId
      submitted.resolve()
      await failed.promise
      throw new TypeError('丢失回执')
    },
    async getSession(sid) {
      return detail({
        session: { id: sid, permission_mode: 'full' },
        messages: [{ ...user, client_message_id: id }], runs: [run],
      })
    },
  })
  chat.sessionId = 's'
  chat.permissionMode = 'ask'
  const sending = chat.send('先询问')
  await submitted.promise
  chat.reset()
  await chat.open('s')
  failed.resolve()
  await sending
  assert.equal(chat.outgoing.length, 0)
  assert.equal(chat.permissionMode, 'ask')
  assert.equal(chat.permissionLimit, 'ask')
})
