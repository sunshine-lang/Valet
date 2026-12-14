import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { createPinia, defineStore, setActivePinia } from 'pinia'
import { reactive } from 'vue'
import ts from 'typescript'
import * as format from '../src/lib/format.ts'
import { groupMessages, stepSummary } from '../src/lib/chatTurns.ts'

const source = await readFile(new URL('../src/stores/traces.ts', import.meta.url), 'utf8')
const compiled = ts.transpileModule(source.replace(/^import .*$/gm, ''), { compilerOptions: {
  target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext,
} }).outputText.replace(/^export /gm, '')

function traces(getRun) {
  setActivePinia(createPinia())
  return new Function('defineStore', 'reactive', 'api', compiled + '\nreturn useTraceStore;')(
    defineStore, reactive, { getRun },
  )()
}

const run = { id: 'one', session_id: 'session', status: 'running', config_snapshot: { model: 'initial' } }
const step = { id: 'a', run_id: 'one', seq: 1, status: 'running', type: 'llm_call' }

test('详情请求回来前的实时步骤和终态不能被旧快照覆盖，仍能补齐遗漏的步骤', async () => {
  const gate = Promise.withResolvers()
  const store = traces(() => gate.promise)
  store.upsertRun(run)
  store.upsertStep(step)
  const load = store.load('one', 'session')
  store.upsertStep({ ...step, status: 'ok' })
  store.upsertStep({ ...step, id: 'c', seq: 3, status: 'ok' })
  store.upsertRun({ ...run, status: 'completed' })
  gate.resolve({ run, steps: [step, { ...step, id: 'b', seq: 2, status: 'ok' }] })
  const result = await load
  assert.equal(result.run.status, 'completed')
  assert.deepEqual(result.steps.map(s => [s.id, s.status]), [['a', 'ok'], ['b', 'ok'], ['c', 'ok']])
})

test('同轮再次打开只采纳最新请求，其他轮的迟到响应只属于原轮', async () => {
  const slow = Promise.withResolvers()
  let count = 0
  const store = traces(async id => {
    if (!count++) return slow.promise
    return { run: { ...run, id, status: 'completed' }, steps: [{ ...step, run_id: id, status: 'ok' }] }
  })
  const first = store.load('one')
  await store.load('two')
  await store.load('one')
  slow.resolve({ run, steps: [] })
  await first
  assert.equal(store.traces.one.steps[0].status, 'ok')
  assert.equal(store.traces.two.run.id, 'two')
})

test('拒绝跨会话、跨运行和步骤混杂的详情', async () => {
  for (const reply of [
    { run: { ...run, session_id: 'other' }, steps: [] },
    { run: { ...run, id: 'other' }, steps: [] },
    { run, steps: [{ ...step, run_id: 'other' }] },
  ]) {
    const store = traces(async () => reply)
    await assert.rejects(store.load('one', 'session'))
    assert.equal(store.traces.one, undefined)
  }
})

test('缺失单价、部分调用缺费用和无用量时不显示确定的零元', () => {
  assert.equal(format.formatRunCost(0), '费用未知')
  assert.equal(format.formatRunCost(null), '费用未知')
  assert.equal(format.formatRunCost(0.02, [{ ...step, cost_cny: null }]), '费用未知')
  assert.equal(format.formatRunCost(0.02, [{ ...step, cost_cny: 0.02 }, { type: 'tool_call', cost_cny: null }]), '¥0.0200')
})

test('摘要只使用真实路径、工具请求或已返回正文，不把请求当作成功结果', () => {
  const call = { ...step, name: 'Model', input: { messages: [{ role: 'user' }] }, output: { tool_calls: [{ name: 'read_file' }] } }
  assert.deepEqual(stepSummary(call).map(s => s.text), ['Model', '1 条消息', 'read_file'])
  const tool = { type: 'tool_call', name: 'read_file', input: { path: '评审.md' } }
  assert.deepEqual(stepSummary(tool), [{ label: '路径', text: '评审.md' }])
  const result = stepSummary({ ...tool, output: { content: '日期'.repeat(400) } })
  assert.match(result[1].text, /节选/)
})

test('模型有最终回复但工具失败时保留异常提示，其他轮次不受影响', () => {
  const runs = { a: { id: 'a', status: 'completed' }, b: { id: 'b', status: 'completed' } }
  const result = groupMessages([
    { role: 'user', id: 'first', run_id: 'a' },
    { role: 'tool', run_id: 'a', content: '{"error":"tool_error","message":"文件不存在"}' },
    { role: 'assistant', run_id: 'a', content: '未找到文件' },
    { role: 'user', id: 'second', run_id: 'b' },
    { role: 'tool', run_id: 'b', content: '{"content":"正常"}' },
  ], runs)
  assert.equal(result[0].toolWarning, '工具失败')
  assert.equal(result[1].toolWarning, undefined)
  assert.equal(result[0].run.status, 'completed')
})
