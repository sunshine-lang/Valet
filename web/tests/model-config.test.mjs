import assert from 'node:assert/strict'
import { test } from 'node:test'
import { effectScope } from 'vue'
import { useConnectionTest } from '../src/composables/useConnectionTest.ts'
import {
  changeBase, changedFields, connectionParams, credentialSource, endpointHost, limitValue,
  modelChanges, modelDraft, modelOptions, normalizeBase, switchProvider,
} from '../src/lib/modelConfig.ts'

const one = {
  id: 'one', base_url: 'https://region.example/v1', env_key_set: true,
  models: [{ id: 'm1', label: 'One', tools: true, image: false }],
}
const two = {
  id: 'two', base_url: 'https://another.example/v1', env_key_set: false,
  models: [{ id: 'm2', label: 'Two', tools: true, image: true }],
}
const custom = { id: 'custom', base_url: '', env_key_set: false, models: [] }
const saved = {
  provider: one.id, api_base: '', api_key_set: false, model: 'm1',
  tool_calling: true, image_input: false, custom_protocol: false,
  max_input_tokens: 131072, max_output_tokens: null, thinking_effort: 'medium', thinking: true,
}

test('密钥来源必须匹配供应商和完整地址，包括路径及端口', () => {
  const config = { ...saved, api_key_set: true }
  const base = normalizeBase(' https://region.example/v1/chat/completions/ ')
  assert.equal(base, one.base_url)
  assert.equal(credentialSource(config, one, base, ''), 'saved')
  assert.equal(credentialSource(saved, one, base, ''), 'environment')
  assert.equal(credentialSource(config, two, base, ''), 'missing')
  for (const target of ['https://region.example/v2', 'https://region.example:444/v1', 'http://region.example/v1']) {
    assert.equal(credentialSource(config, one, target, ''), 'missing')
    assert.equal(credentialSource(config, one, target, ' key '), 'entered')
  }
  for (const bad of ['https://a.example/?key=x', 'ftp://b.example', 'https://a:b@c.example', 'https://a.example/#f',
    'https://a.example:0', 'http://b.example:', 'https://a.example:70000', 'https://a.example/ x', 'not a url']) {
    assert.equal(endpointHost(bad), '')
    assert.equal(credentialSource(config, one, bad, 'key'), 'missing')
  }
})

test('改路径清除手填密钥，改供应商重置地址和模型，回到原连接不回显密钥', () => {
  const source = { ...saved, api_base: 'https://gateway.example/v1', api_key_set: true, model: 'm3' }
  const draft = modelDraft(source, one)
  draft.api_key = 'test'
  changeBase(draft, source.api_base + '/chat/completions/')
  assert.equal(draft.api_key, 'test')
  changeBase(draft, 'https://gateway.example/v2')
  assert.equal(draft.api_key, '')
  draft.api_key = 'new'
  draft.thinking_effort = 'off'
  const next = switchProvider(draft, source, two)
  assert.equal(next.api_base, two.base_url)
  assert.equal(next.api_key, '')
  assert.equal(next.model, 'm2')
  assert.equal(next.thinking_effort, 'off')
  const manual = switchProvider(next, source, custom)
  assert.equal(manual.api_base, '')
  assert.equal(manual.model, '')
  assert.equal(manual.manual, true)
  const restored = switchProvider(manual, source, one)
  assert.equal(restored.api_base, source.api_base)
  assert.equal(restored.model, 'm3')
  assert.equal(restored.api_key, '')
})

test('测试使用正在编辑的模型、强度和协议，保存只提交变化，首填密钥绑定所见区域', () => {
  const draft = modelDraft(saved, one)
  assert.deepEqual(modelChanges(saved, one, draft), {})
  draft.thinking_effort = 'off'
  assert.deepEqual(modelChanges(saved, one, draft), { thinking_effort: 'off', thinking: false })
  draft.api_key = ' fixture '
  draft.custom_protocol = true
  assert.equal(connectionParams(draft, one).custom_protocol, false)
  draft.model = ' team-model '
  assert.deepEqual(connectionParams(draft, one), {
    api_base: one.base_url, api_key: 'fixture', provider: one.id, model: 'team-model',
    thinking_effort: 'off', thinking: false, custom_protocol: true,
  })
  const changes = modelChanges(saved, one, draft)
  assert.equal(changes.api_base, one.base_url)
  assert.equal(changes.api_key, 'fixture')
  assert.equal(changes.custom_protocol, true)
  assert.equal('max_input_tokens' in changes, false)
  assert.deepEqual(changedFields({ temperature: 0.2, max_steps: 5 }, { temperature: 0.4, max_steps: 5 }), { temperature: 0.4 })
})

test('快选仅含当前目录和当前手填项，同名不重复，自定义连接不混入其他目录', () => {
  assert.deepEqual(modelOptions(one, 'm1'), [{ id: 'm1', label: 'One' }])
  assert.deepEqual(modelOptions(one, 'team').map(item => item.id), ['team', 'm1'])
  assert.deepEqual(modelOptions(custom, 'team'), [{ id: 'team', label: 'team' }])
  assert.deepEqual(modelOptions(two, 'm2').map(item => item.id), ['m2'])
})

test('上下文上限区分留空、整数、K 和无效输入，不静默清除非法数值', () => {
  assert.equal(limitValue(''), null)
  assert.equal(limitValue('8k'), 8192)
  assert.equal(limitValue('2000000'), 2000000)
  for (const input of ['1.1', 'abc', '-1', '0', '2000001', '4096K']) assert.equal(limitValue(input), undefined)
  const draft = { ...modelDraft(saved, one), input: '0' }
  assert.throws(() => modelChanges(saved, one, draft))
})

test('连接测试防重复，修改后旧成功不能盖过新失败，关闭弹窗后忽略迟到响应', async () => {
  const scope = effectScope()
  const probe = scope.run(useConnectionTest)
  const first = Promise.withResolvers()
  const second = Promise.withResolvers()
  let signal, calls = 0
  const a = probe.test(s => { signal = s; calls++; return first.promise })
  await probe.test(() => { calls++; return first.promise })
  assert.equal(calls, 1)
  assert.equal(probe.testing.value, true)
  probe.invalidate()
  assert.equal(signal.aborted, true)
  await probe.test(async () => { throw new Error('鉴权失败') })
  first.resolve({ ok: true })
  await a
  assert.deepEqual(probe.notice.value, { kind: 'error', message: '鉴权失败' })
  const b = probe.test(() => second.promise)
  scope.stop()
  second.resolve({ ok: true })
  await b
  assert.equal(probe.notice.value, undefined)
})
