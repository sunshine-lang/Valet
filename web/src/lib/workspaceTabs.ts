// 右侧栏标签的纯状态操作。组件和 Pinia store 只负责保存与渲染，标签归属规则集中在这里。

export type TabKind = 'new' | 'run'

export interface WorkspaceTab {
  id: string
  kind: TabKind
  title: string
  runId?: string
  round?: number
  /** 新标签页的搜索草稿。 */
  input: string
  /** 切走前记录的滚动位置，回到标签时恢复。 */
  scrollTop: number
}

export interface SessionPanel {
  tabs: WorkspaceTab[]
  activeId: string | null
  open: boolean
  expanded: boolean
  /** 拖动后的像素宽度；null 表示使用默认比例。 */
  width: number | null
}

export const NEW_SESSION_KEY = '~new'
export const PANEL_DEFAULT_RATIO = 0.444
export const PANEL_MIN_WIDTH = 376
export const PANEL_MAX_RATIO = 0.52
export const PANEL_MAIN_MIN_WIDTH = 315
export const PANEL_RIGHT_MIN_WIDTH = 300

export function emptyPanel(): SessionPanel {
  return { tabs: [], activeId: null, open: false, expanded: false, width: null }
}

function freshNewTab(): WorkspaceTab {
  return { id: 'new', kind: 'new', title: '新标签页', input: '', scrollTop: 0 }
}

export function activeTab(panel: SessionPanel): WorkspaceTab | undefined {
  return panel.tabs.find((tab) => tab.id === panel.activeId)
}

export function openTab(panel: SessionPanel, id: string): WorkspaceTab | undefined {
  return panel.tabs.find((tab) => tab.id === id)
}

export function openPanel(panel: SessionPanel) {
  panel.open = true
  if (!panel.tabs.length) panel.tabs.push(freshNewTab())
  if (!panel.tabs.some((tab) => tab.id === panel.activeId)) {
    panel.activeId = panel.tabs[panel.tabs.length - 1].id
  }
  return panel
}

export function collapsePanel(panel: SessionPanel) {
  // 收起保留标签、草稿和滚动位置，只退出面板与放大状态。
  panel.open = false
  panel.expanded = false
}

export function togglePanel(panel: SessionPanel) {
  if (panel.open) collapsePanel(panel)
  else openPanel(panel)
}

export function addNewTab(panel: SessionPanel): WorkspaceTab {
  panel.open = true
  const existing = panel.tabs.find((tab) => tab.kind === 'new')
  if (existing) {
    panel.activeId = existing.id
    return existing
  }
  const tab = freshNewTab()
  panel.tabs.push(tab)
  panel.activeId = tab.id
  return tab
}

export function openRunTab(panel: SessionPanel, runId: string, round: number): WorkspaceTab {
  panel.open = true
  const existing = panel.tabs.find((tab) => tab.kind === 'run' && tab.runId === runId)
  if (existing) {
    panel.activeId = existing.id
    return existing
  }
  const tab: WorkspaceTab = {
    id: `run:${runId}`,
    kind: 'run',
    title: `第 ${round} 轮详情`,
    runId,
    round,
    input: '',
    scrollTop: 0,
  }
  panel.tabs.push(tab)
  panel.activeId = tab.id
  return tab
}

export function activateTab(panel: SessionPanel, id: string) {
  if (panel.tabs.some((tab) => tab.id === id)) panel.activeId = id
}

export function closeTab(panel: SessionPanel, id: string) {
  const index = panel.tabs.findIndex((tab) => tab.id === id)
  if (index < 0) return
  const closingActive = panel.activeId === id
  panel.tabs.splice(index, 1)
  // 关闭最后一项后回到新标签页，面板保持打开，可以继续新增。
  if (!panel.tabs.length) {
    const tab = freshNewTab()
    panel.tabs.push(tab)
    panel.activeId = tab.id
    return
  }
  if (closingActive) {
    const next = panel.tabs[index] ?? panel.tabs[index - 1]
    panel.activeId = next.id
  }
}

export function setTabInput(panel: SessionPanel, id: string, value: string) {
  const tab = openTab(panel, id)
  if (tab) tab.input = value
}

export function setTabScroll(panel: SessionPanel, id: string, top: number) {
  const tab = openTab(panel, id)
  if (tab) tab.scrollTop = Math.max(0, top)
}

export function setPanelExpanded(panel: SessionPanel, expanded: boolean) {
  panel.expanded = expanded
}

export function togglePanelExpanded(panel: SessionPanel) {
  panel.expanded = !panel.expanded
}

/** 右侧栏宽度：默认约 44.4%，限制在 376 px 与可用宽度的 52% 之间，并为主列保留约 315 px。 */
export function clampPanelWidth(width: number, available: number): number {
  const lower = Math.min(PANEL_MIN_WIDTH, Math.max(PANEL_RIGHT_MIN_WIDTH, available - PANEL_MAIN_MIN_WIDTH))
  const upper = Math.max(lower, Math.min(available * PANEL_MAX_RATIO, available - PANEL_MAIN_MIN_WIDTH))
  return Math.round(Math.min(Math.max(width, lower), upper))
}

export function defaultPanelWidth(available: number): number {
  return clampPanelWidth(available * PANEL_DEFAULT_RATIO, available)
}

/**
 * 首发建立会话后，把临时新会话的标签组迁到真实会话 ID。
 * 目标组已存在时按标签 ID 合并，保留目标原来的打开状态和活动项。
 */
export function migratePanelGroup(
  groups: Record<string, SessionPanel>,
  from: string,
  to: string,
) {
  if (from === to) return
  const source = groups[from]
  if (!source) return
  const target = groups[to]
  if (!target) {
    groups[to] = source
    delete groups[from]
    return
  }
  for (const tab of source.tabs) {
    if (!target.tabs.some((existing) => existing.id === tab.id)) target.tabs.push(tab)
  }
  if (!target.activeId && source.activeId && target.tabs.some((tab) => tab.id === source.activeId)) {
    target.activeId = source.activeId
  }
  if (!target.open && source.open) target.open = true
  if (source.expanded) target.expanded = true
  if (source.width != null) target.width = source.width
  delete groups[from]
}
