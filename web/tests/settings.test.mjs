import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { test } from 'node:test'
import { createPinia } from 'pinia'
import ts from 'typescript'
import { createMemoryHistory, createRouter } from 'vue-router'
import { ApiError } from '../src/lib/api.ts'
import { settingsLocation, settingsSection } from '../src/lib/settings.ts'
import { composerShortcut, workspaceShortcut } from '../src/lib/shortcuts.ts'

test('同页打开设置及切换分类只占一条历史记录，返回时保留会话、查询参数和锚点', async () => {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/c/:id', name: 'chat', component: {} }],
  })
  const current = () => router.currentRoute.value
  const origin = '/c/A?from=search#reply'
  await router.push(origin)
  assert.equal(settingsSection(current()), undefined)
  await router.push(settingsLocation(current(), 'appearance'))
  assert.equal(settingsSection(current()).id, 'appearance')
  await router.replace(settingsLocation(current(), 'model'))
  assert.equal(settingsSection(current()).label, '模型服务')
  assert.equal(current().params.id, 'A')
  assert.equal(router.resolve(settingsLocation(current())).fullPath, origin)
  const returned = new Promise(resolve => router.afterEach(() => resolve()))
  router.back()
  await returned
  assert.equal(current().fullPath, origin)
})

test('旧设置链接定位对应页，关闭回首页，运行详情不会误开设置', () => {
  const direct = { name: 'settings', params: { section: 'model' }, query: {} }
  assert.equal(settingsSection(direct).id, 'model')
  assert.equal(settingsLocation(direct, 'tools'), '/settings/tools')
  assert.equal(settingsLocation(direct), '/')
  assert.equal(settingsSection({ name: 'settings-run', params: { id: 'r' }, query: {} }), undefined)
  assert.equal(settingsSection({ name: 'home', query: { settings: 'runs' } }), undefined)
})

const key = (key, mods) => ({ key, ctrlKey: false, metaKey: false, ...mods })

test('新对话和侧栏只接管完整的 Ctrl 或 ⌘ 组合，不拦截输入法和已处理按键', () => {
  for (const mod of [{ ctrlKey: true }, { metaKey: true }]) {
    assert.equal(workspaceShortcut(key('K', mod)), 'newChat')
    assert.equal(workspaceShortcut(key('b', mod)), 'sidebar')
    for (const extra of [{ altKey: true }, { shiftKey: true }, { isComposing: true }, { keyCode: 229 }, { defaultPrevented: true }]) {
      assert.equal(workspaceShortcut(key('k', { ...mod, ...extra })), undefined)
    }
  }
  assert.equal(workspaceShortcut(key('k')), undefined)
  assert.equal(workspaceShortcut(key('k', { ctrlKey: true, metaKey: true })), undefined)
})

test('技能菜单优先处理方向、确认和退出。中文选词与换行不发送', () => {
  assert.equal(composerShortcut(key('Enter'), false), 'send')
  assert.equal(composerShortcut(key('Enter'), true), 'choose')
  for (const [name, action] of [['ArrowDown', 'next'], ['ArrowUp', 'previous'], ['Escape', 'close']]) {
    assert.equal(composerShortcut(key(name), true), action)
    assert.equal(composerShortcut(key(name), false), undefined)
  }
  for (const picking of [true, false]) {
    for (const extra of [{ isComposing: true }, { keyCode: 229 }, { shiftKey: true }, { defaultPrevented: true }]) {
      assert.equal(composerShortcut(key('Enter', extra), picking), undefined)
    }
  }
})

const source = await readFile(new URL('../src/stores/agentConfig.ts', import.meta.url), 'utf8')
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
})
const require = createRequire(import.meta.url)
function configWith(api) {
  const store = {}
  new Function('require', 'exports', outputText)(
    id => id === '@/lib/api' ? { api, ApiError } : require(id), store,
  )
  return store.useAgentConfigStore(createPinia())
}

test('聊天与设置合并在途读取，保存合入最新字段，迟到的旧配置不会覆盖已保存值', async () => {
  const stale = Promise.withResolvers()
  let reads = 0
  const settings = configWith({
    getAgentConfig: async () => ++reads === 1 ? stale.promise : { config: { model: 'old', temperature: 0.2 } },
    async updateAgentConfig(config) { return { config } },
  })
  const initial = settings.load()
  const duplicate = settings.load()
  assert.equal(reads, 1)
  await settings.save({ model: 'new' })
  stale.resolve({ config: { model: 'old', temperature: 0 } })
  for (const result of [await initial, await duplicate, settings.config]) {
    assert.deepEqual(result, { model: 'new', temperature: 0.2 })
  }
})

test('保存失败保留已生效的配置，解除保存状态并允许重试', async () => {
  let attempts = 0
  const settings = configWith({
    async getAgentConfig() { return { config: { model: 'old' } } },
    async updateAgentConfig(config) {
      if (++attempts === 1) throw new Error('failed')
      return { config }
    },
  })
  await settings.load()
  await assert.rejects(settings.save({ model: 'new' }), /failed/)
  assert.equal(settings.config.model, 'old')
  assert.equal(settings.saving, false)
  await settings.save({ model: 'new' })
  assert.equal(settings.config.model, 'new')
})

test('保存时重开设置等待在途写入，重复提交不会再次写入', async () => {
  const done = Promise.withResolvers()
  let writes = 0
  const settings = configWith({
    async getAgentConfig() { return { config: { model: 'old' } } },
    async updateAgentConfig() { writes++; return done.promise },
  })
  const saved = settings.save({ model: 'new' })
  const reopened = settings.load()
  await settings.save({ model: 'duplicate' })
  assert.equal(settings.saving, true)
  done.resolve({ config: { model: 'new' } })
  await saved
  assert.equal((await reopened).model, 'new')
  assert.equal(writes, 1)
})

test('保存前发现连接或模型已在别处改动，拒绝将旧表单的密钥和参数写入新目标', async () => {
  const original = { provider: 'one', api_base: 'https://one.invalid', model: 'm1' }
  for (const change of [{ provider: 'two' }, { api_base: 'https://two.invalid' }, { model: 'm2' }]) {
    let writes = 0
    const settings = configWith({
      async getAgentConfig() { return { config: { ...original, ...change } } },
      async updateAgentConfig() { writes++ },
    })
    await assert.rejects(settings.save(() => ({ api_key: 'fixture' }), original), { status: 409 })
    assert.equal(writes, 0)
    assert.equal(settings.saving, false)
  }
})

test('切换单个工具时合并服务端的最新开关，不复写未编辑的参数', async () => {
  let current = { enabled_tools: ['calculator'], temperature: 0.2 }
  const settings = configWith({
    async getAgentConfig() { return { config: current } },
    async updateAgentConfig(config) { current = config; return { config } },
  })
  await settings.load()
  current = { enabled_tools: ['calculator', 'ls'], temperature: 0.1 }
  await settings.setTool('calculator', false)
  assert.deepEqual(settings.config, { enabled_tools: ['ls'], temperature: 0.1 })
  await settings.setTool('read_file', true)
  assert.deepEqual(settings.config.enabled_tools, ['ls', 'read_file'])
})
