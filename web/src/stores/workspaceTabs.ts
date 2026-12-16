import { defineStore } from 'pinia'
import { reactive } from 'vue'
import * as rules from '@/lib/workspaceTabs'
import type { SessionPanel } from '@/lib/workspaceTabs'

/**
 * 右侧栏标签按会话分组。临时新会话使用 NEW_SESSION_KEY，
 * 首发建立会话后由 ChatView 迁到真实会话 ID。
 */
export const useWorkspaceTabsStore = defineStore('workspaceTabs', () => {
  const groups = reactive<Record<string, SessionPanel>>({})

  function panelFor(key: string): SessionPanel {
    if (!groups[key]) groups[key] = rules.emptyPanel()
    return groups[key]
  }

  function open(key: string) {
    return rules.openPanel(panelFor(key))
  }

  function collapse(key: string) {
    const panel = groups[key]
    if (panel) rules.collapsePanel(panel)
  }

  function toggle(key: string) {
    if (panelFor(key).open) collapse(key)
    else open(key)
  }

  function addNew(key: string) {
    return rules.addNewTab(panelFor(key))
  }

  function openRun(key: string, runId: string, round: number) {
    return rules.openRunTab(panelFor(key), runId, round)
  }

  function activate(key: string, id: string) {
    rules.activateTab(panelFor(key), id)
  }

  function close(key: string, id: string) {
    rules.closeTab(panelFor(key), id)
  }

  function setInput(key: string, id: string, value: string) {
    rules.setTabInput(panelFor(key), id, value)
  }

  function setScroll(key: string, id: string, top: number) {
    rules.setTabScroll(panelFor(key), id, top)
  }

  function setExpanded(key: string, expanded: boolean) {
    rules.setPanelExpanded(panelFor(key), expanded)
  }

  function toggleExpanded(key: string) {
    rules.togglePanelExpanded(panelFor(key))
  }

  function setWidth(key: string, width: number | null) {
    panelFor(key).width = width
  }

  function migrate(from: string, to: string) {
    rules.migratePanelGroup(groups, from, to)
  }

  function forget(key: string) {
    delete groups[key]
  }

  return {
    groups,
    panelFor,
    open,
    collapse,
    toggle,
    addNew,
    openRun,
    activate,
    close,
    setInput,
    setScroll,
    setExpanded,
    toggleExpanded,
    setWidth,
    migrate,
    forget,
  }
})
