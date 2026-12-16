import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { createPinia, defineStore, setActivePinia } from 'pinia'
import { reactive } from 'vue'
import ts from 'typescript'
import * as tabs from '../src/lib/workspaceTabs.ts'
import { SEARCH_UNAVAILABLE, WORKSPACE_CAPABILITIES } from '../src/lib/workspaceCapabilities.ts'

const storeSource = await readFile(new URL('../src/stores/workspaceTabs.ts', import.meta.url), 'utf8')
const compiledStore = ts.transpileModule(storeSource.replace(/^import .*$/gm, ''), {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext },
}).outputText.replace(/^export /gm, '')

function makeStore() {
  setActivePinia(createPinia())
  return new Function('defineStore', 'reactive', 'rules', compiledStore + '\nreturn useWorkspaceTabsStore;')(
    defineStore, reactive, tabs,
  )()
}

test('打开侧栏先进入新标签页，本轮详情按运行编号复用标签', () => {
  const panel = tabs.emptyPanel()
  tabs.openPanel(panel)
  assert.equal(panel.open, true)
  assert.deepEqual(panel.tabs.map(tab => [tab.id, tab.kind, tab.title]), [['new', 'new', '新标签页']])
  assert.equal(panel.activeId, 'new')

  const first = tabs.openRunTab(panel, 'r1', 1)
  const again = tabs.openRunTab(panel, 'r1', 1)
  assert.equal(first, again)
  assert.equal(panel.tabs.length, 2)
  assert.equal(panel.activeId, 'run:r1')
  assert.equal(tabs.activeTab(panel).title, '第 1 轮详情')

  tabs.openRunTab(panel, 'r2', 2)
  assert.deepEqual(panel.tabs.map(tab => tab.id), ['new', 'run:r1', 'run:r2'])
  tabs.activateTab(panel, 'run:r1')
  assert.equal(tabs.activeTab(panel).runId, 'r1')
  // 再加新标签不会制造第二个新标签页。
  tabs.addNewTab(panel)
  assert.equal(panel.tabs.length, 3)
  assert.equal(panel.activeId, 'new')
})

test('关闭非活动标签不改变当前阅读位置，关闭活动项选中相邻标签，最后一项回到新标签页', () => {
  const panel = tabs.emptyPanel()
  tabs.openPanel(panel)
  tabs.openRunTab(panel, 'r1', 1)
  tabs.openRunTab(panel, 'r2', 2)
  tabs.activateTab(panel, 'run:r1')

  tabs.closeTab(panel, 'new')
  assert.equal(panel.activeId, 'run:r1')
  assert.deepEqual(panel.tabs.map(tab => tab.id), ['run:r1', 'run:r2'])

  tabs.closeTab(panel, 'run:r1')
  assert.equal(panel.activeId, 'run:r2')

  tabs.closeTab(panel, 'run:r2')
  assert.deepEqual(panel.tabs.map(tab => [tab.id, tab.kind]), [['new', 'new']])
  assert.equal(panel.activeId, 'new')
  assert.equal(panel.open, true)
})

test('每个标签保留自己的草稿和滚动位置，收起再打开不丢失', () => {
  const panel = tabs.emptyPanel()
  tabs.openPanel(panel)
  tabs.setTabInput(panel, 'new', '检查最近改动')
  tabs.setTabScroll(panel, 'new', 96)
  tabs.openRunTab(panel, 'r1', 1)
  tabs.setTabScroll(panel, 'run:r1', 240)

  tabs.activateTab(panel, 'new')
  assert.equal(tabs.activeTab(panel).input, '检查最近改动')
  assert.equal(tabs.activeTab(panel).scrollTop, 96)

  tabs.togglePanelExpanded(panel)
  assert.equal(panel.expanded, true)
  tabs.collapsePanel(panel)
  assert.equal(panel.open, false)
  assert.equal(panel.expanded, false)
  assert.deepEqual(panel.tabs.map(tab => tab.id), ['new', 'run:r1'])

  tabs.togglePanel(panel)
  assert.equal(panel.open, true)
  assert.equal(panel.activeId, 'new')
  assert.equal(tabs.openTab(panel, 'run:r1').scrollTop, 240)
})

test('宽度限制在 376 px 与 52% 之间，并为主列保留约 315 px', () => {
  assert.equal(tabs.clampPanelWidth(200, 1024), 376)
  assert.equal(tabs.clampPanelWidth(900, 1024), 532)
  assert.equal(tabs.clampPanelWidth(460, 1024), 460)
  assert.equal(tabs.defaultPanelWidth(1024), 455)
  assert.equal(tabs.clampPanelWidth(500, 900), 468)
  // 可用宽度不足时允许低于 376，但不挤掉主列最小宽度。
  const narrow = tabs.clampPanelWidth(500, 650)
  assert.equal(narrow, 335)
  assert.ok(narrow + 315 <= 650)
})

test('会话之间标签互相隔离，首发建立会话后临时标签迁到真实会话', () => {
  const groups = {}
  const a = groups['~new'] = tabs.openPanel(tabs.emptyPanel())
  tabs.openRunTab(a, 'run-a', 1)
  tabs.setTabInput(a, 'new', '准备发送的问题')
  tabs.setTabScroll(a, 'run:run-a', 180)

  const b = tabs.openPanel(tabs.emptyPanel())
  tabs.openRunTab(b, 'run-b', 1)
  assert.equal(b.tabs.some(tab => tab.runId === 'run-a'), false)

  tabs.migratePanelGroup(groups, '~new', 'session-a')
  assert.equal(groups['~new'], undefined)
  assert.equal(groups['session-a'], a)
  assert.equal(groups['session-a'].open, true)
  assert.equal(groups['session-a'].activeId, 'run:run-a')
  assert.equal(tabs.openTab(groups['session-a'], 'new').input, '准备发送的问题')
  assert.equal(tabs.openTab(groups['session-a'], 'run:run-a').scrollTop, 180)
  assert.deepEqual(b.tabs.map(tab => tab.id), ['new', 'run:run-b'])
})

test('迁移到已有标签组时按标签 ID 合并，不重复同一运行', () => {
  const groups = {}
  const source = tabs.openPanel(tabs.emptyPanel())
  tabs.openRunTab(source, 'same', 1)
  groups['~new'] = source
  const target = tabs.emptyPanel()
  target.open = true
  tabs.openRunTab(target, 'same', 1)
  groups.target = target

  tabs.migratePanelGroup(groups, '~new', 'target')
  assert.equal(groups['~new'], undefined)
  assert.deepEqual(groups.target.tabs.map(tab => tab.id), ['run:same', 'new'])
  assert.equal(groups.target.activeId, 'run:same')
})

test('侧栏 store 按会话保存面板，删除会话只清理该会话', () => {
  const store = makeStore()
  store.open(tabs.NEW_SESSION_KEY)
  store.openRun(tabs.NEW_SESSION_KEY, 'r1', 1)
  store.setInput(tabs.NEW_SESSION_KEY, 'new', 'N 的草稿')
  assert.equal(store.panelFor('B').open, false)
  store.open('B')
  assert.deepEqual(store.panelFor('B').tabs.map(tab => tab.id), ['new'])
  assert.equal(store.panelFor(tabs.NEW_SESSION_KEY).open, true)
  assert.equal(store.panelFor(tabs.NEW_SESSION_KEY).tabs.length, 2)

  store.migrate(tabs.NEW_SESSION_KEY, 'session')
  assert.equal(store.groups[tabs.NEW_SESSION_KEY], undefined)
  assert.deepEqual(store.panelFor('session').tabs.map(tab => tab.id), ['new', 'run:r1'])
  assert.equal(store.panelFor('session').tabs[0].input, 'N 的草稿')

  store.forget('B')
  assert.equal(store.groups['B'], undefined)
  assert.equal(store.panelFor('session').tabs.length, 2)
})

test('未接入的入口标明状态与具体限制，不提供模拟命令或伪造页面', () => {
  assert.equal(WORKSPACE_CAPABILITIES.length, 4)
  for (const capability of WORKSPACE_CAPABILITIES) {
    assert.ok(capability.reason.length > 12)
    assert.ok(['pending', 'unavailable'].includes(capability.status))
    assert.ok(capability.statusLabel.length > 0)
  }
  const unavailable = WORKSPACE_CAPABILITIES.filter(capability => capability.status === 'unavailable')
  assert.deepEqual(unavailable.map(capability => capability.id), ['terminal', 'page'])
  assert.match(unavailable[0].reason, /没有交互式终端/)
  assert.match(unavailable[1].reason, /没有实时浏览器/)
  assert.match(SEARCH_UNAVAILABLE, /尚未接入/)
})

test('右侧栏提供标签条、溢出列表、拖动与放大还原入口，详情并入标签', async () => {
  const panel = await readFile(new URL('../src/components/WorkspacePanel.vue', import.meta.url), 'utf8')
  for (const needle of [
    'role="tablist"', 'aria-label="新建标签"', 'aria-label="全部标签"', "aria-label=\"收起右侧栏\"",
    '放大侧栏', 'role="separator"', '@dblclick="resetWidth"', '@keydown="onSeparatorKey"',
    'tabs.close(sessionKey, tab.id)', 'embedded',
  ]) {
    assert.ok(panel.includes(needle), needle)
  }
  const chat = await readFile(new URL('../src/views/ChatView.vue', import.meta.url), 'utf8')
  assert.ok(chat.includes('tabs.migrate(NEW_SESSION_KEY, id)'))
  assert.ok(chat.includes('<WorkspacePanel v-if="panelOpen"'))
  assert.equal(chat.includes('traceRunId'), false)

  const page = await readFile(new URL('../src/components/NewTabPage.vue', import.meta.url), 'utf8')
  for (const needle of ['WORKSPACE_CAPABILITIES', 'SEARCH_UNAVAILABLE', 'role="status"', 'placeholder="搜索文件或输入 URL"']) {
    assert.ok(page.includes(needle), needle)
  }
  const sidebar = await readFile(new URL('../src/components/AppSidebar.vue', import.meta.url), 'utf8')
  assert.ok(sidebar.includes('workspaceTabs.forget(session.id)'))
})
