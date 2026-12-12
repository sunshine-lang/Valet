import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { acceptHMRUpdate, createPinia, defineStore, setActivePinia } from 'pinia'
import ts from 'typescript'
import { computed, ref } from 'vue'

const source = await readFile(new URL('../src/stores/chat.ts', import.meta.url), 'utf8')

// 使用真实 Pinia，按用例替换网络和追踪依赖。
function loadStore(code, hot, overrides = {}) {
  const dependencies = {
    acceptHMRUpdate,
    defineStore,
    computed,
    ref,
    hot,
    toast: { error() {} },
    api: {
      async updateMessageFeedback(messageId, feedback) {
        return { message_id: messageId, feedback }
      },
    },
    ApiError: class extends Error {},
    useSessionsStore: () => ({}),
    useTraceStore: () => ({}),
    ...overrides,
  }
  const prepared = code
    .replace(/^import .*\n/gm, '')
    .replace('export const useChatStore', 'const useChatStore')
    .replaceAll('import.meta.hot', 'hot')
  const compiled = ts.transpileModule(prepared, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext },
  }).outputText
  return new Function(...Object.keys(dependencies), `${compiled}\nreturn useChatStore;`)(
    ...Object.values(dependencies),
  )
}

test('热更新新增反馈方法时，已打开的对话保留消息且能点赞', async () => {
  setActivePinia(createPinia())
  const hot = {
    data: {},
    accept(handler) { this.handler = handler },
    invalidate() { assert.fail('热更新不应要求重建对话页面') },
  }
  // 模拟用户先打开旧页面，再热更新加入反馈方法。
  const oldSource = source
    .replace(/\n  async function setFeedback\([\s\S]*?\n  }\n/, '\n')
    .replace('\n    setFeedback,', '')
  const oldDefinition = loadStore(oldSource, hot)
  const opened = oldDefinition()
  opened.messages = [{ id: 'assistant-1', content: '现有回复', feedback: null }]
  assert.equal(opened.setFeedback, undefined)
  assert.equal(typeof hot.handler, 'function', '已有聊天状态必须注册热更新，才能接收新增反馈方法')

  const replacement = loadStore(source, { data: {}, accept() {} })
  hot.handler({ useChatStore: replacement })
  assert.equal(oldDefinition(), opened)
  assert.equal(opened.messages[0].content, '现有回复')
  assert.equal(typeof opened.setFeedback, 'function')
  const feedback = { rating: 'like', reasons: [], comment: '' }
  await opened.setFeedback('assistant-1', feedback)
  assert.deepEqual(opened.messages[0].feedback, feedback)
})

for (const switchAway of [false, true]) {
  test(switchAway ? '切走后保留原会话追踪，后续消息不进入新会话' : '当前会话的每个步骤和运行事件只记录一次', async () => {
    setActivePinia(createPinia())
    const recorded = []
    const fileRequests = []
    const run = { id: 'r1', session_id: 'first', status: 'running' }
    const step = { id: 's1', run_id: run.id, status: 'running' }
    const chat = loadStore(source, undefined, {
      useSessionsStore: () => ({ refresh() {}, refreshUsage() {} }),
      useTraceStore: () => ({
        upsertRun: (r) => recorded.push([r.id, r.status]),
        upsertStep: (s) => recorded.push([s.id, s.status]),
      }),
      api: {
        async listFiles(id) {
          fileRequests.push(id)
          return { files: [{ zone: 'outputs', name: id + '.txt' }] }
        },
        async createSession() { return { id: 'first' } },
        async getSession(id) {
          return { session: { id }, messages: [{ id: 'other' }], runs: [], pending_confirmation: null }
        },
        async sendMessage(id, text, files, skills, permission, emit) {
          emit({ event: 'run.started', data: { run, user_message: { id: 'user', seq: 1 } } })
          if (switchAway) await chat.open('second')
          emit({ event: 'step.started', data: step })
          emit({ event: 'step.completed', data: { ...step, status: 'ok' } })
          emit({ event: 'message.completed', data: { id: 'reply', role: 'assistant' } })
          emit({ event: 'run.finished', data: { ...run, status: 'completed' } })
        },
      },
    })()

    await chat.send('你好')
    assert.deepEqual(recorded, [['r1', 'running'], ['s1', 'running'], ['s1', 'ok'], ['r1', 'completed']])
    assert.equal(chat.sessionId, switchAway ? 'second' : 'first')
    assert.deepEqual(fileRequests, [chat.sessionId])
    assert.equal(chat.outputs[0].name, chat.sessionId + '.txt')
    assert.deepEqual(chat.messages.map((m) => m.id), switchAway ? ['other'] : ['user', 'reply'])
    assert.deepEqual(chat.runs.map((r) => r.status), switchAway ? [] : ['completed'])
    assert.equal(chat.busy, false)
  })
}

test('打开已有会话即加载交付物，切换后忽略迟到的文件列表', async () => {
  setActivePinia(createPinia())
  const calls = []
  let finishOld
  const chat = loadStore(source, undefined, {
    api: {
      async getSession(id) {
        return { session: { id }, messages: [], runs: [], pending_confirmation: null }
      },
      listFiles(id) {
        calls.push(id)
        if (id === 'old') return new Promise(resolve => { finishOld = resolve })
        return Promise.resolve({ files: [
          { zone: 'uploads', name: 'input.txt' },
          { zone: 'outputs', name: id + '.txt' },
        ] })
      },
    },
  })()
  await chat.open('first')
  assert.deepEqual(chat.outputs.map(f => f.name), ['first.txt'])
  const pending = chat.open('old')
  assert.deepEqual(chat.outputs, [])
  await chat.open('second')
  finishOld({ files: [{ zone: 'outputs', name: 'old.txt' }] })
  await pending
  assert.deepEqual(chat.outputs.map(f => f.name), ['second.txt'])
  assert.deepEqual(calls, ['first', 'old', 'second'])
  chat.reset()
  assert.deepEqual(chat.outputs, [])
})
