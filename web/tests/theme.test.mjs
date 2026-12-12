import assert from 'node:assert/strict'
import { test } from 'node:test'
import { effectScope, nextTick } from 'vue'

test('外观沿用旧偏好，关闭设置后仍跟随系统，刷新后保留手选主题', async (t) => {
  const saved = new Map([['valet-theme', 'light']])
  const classes = new Set()
  const classList = { add: c => classes.add(c), remove: c => classes.delete(c) }
  const media = Object.assign(new EventTarget(), { matches: true })
  async function systemDark(matches) {
    media.matches = matches
    media.dispatchEvent(Object.assign(new Event('change'), { matches }))
    await nextTick()
  }

  // VueUse 在模块加载时判断浏览器环境。只替换宿主接口，实际运行偏好存储和媒体查询监听。
  const hasStorage = 'Storage' in globalThis
  globalThis.Storage ??= class {}
  globalThis.document = { querySelector: name => name === 'html' ? { classList } : null }
  globalThis.window = Object.assign(new EventTarget(), {
    document,
    localStorage: { getItem: key => saved.get(key) ?? null, setItem: (key, value) => saved.set(key, value) },
    matchMedia: () => media,
  })
  t.after(() => {
    delete globalThis.window
    delete globalThis.document
    if (!hasStorage) delete globalThis.Storage
  })
  const { useTheme } = await import('../src/composables/useTheme.ts')
  const app = effectScope()
  const settings = effectScope()
  const current = app.run(useTheme)
  const { preference } = settings.run(useTheme)
  await nextTick()
  assert.equal(current.preference, preference)
  assert.deepEqual([...classes], ['light'])

  preference.value = 'auto'
  await nextTick()
  assert.equal(saved.get('valet-theme'), 'auto')
  assert.deepEqual([...classes], ['dark'])
  settings.stop()
  await systemDark(false)
  assert.deepEqual([...classes], ['light'])
  assert.equal(current.preference.value, 'auto')

  current.preference.value = 'dark'
  await nextTick()
  await systemDark(true)
  await systemDark(false)
  assert.deepEqual([...classes], ['dark'])
  app.stop()
  const reloaded = effectScope()
  assert.equal(reloaded.run(useTheme).preference.value, 'dark')
  reloaded.stop()
})
