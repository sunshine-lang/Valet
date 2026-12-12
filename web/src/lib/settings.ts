import type { RouteLocationNormalizedLoaded } from 'vue-router'

export const sections = [
  { id: 'general', label: '通用', title: '通用' },
  { id: 'appearance', label: '外观', title: '外观' },
  { id: 'model', label: '模型服务', title: '模型供应商' },
  { id: 'tools', label: '工具', title: '工具权限' },
  { id: 'shortcuts', label: '快捷键', title: '键盘快捷键' },
] as const

export type SettingsSection = typeof sections[number]['id']
export type SettingsTrigger = 'account' | 'model' | 'setup' | 'sidebar'
type Location = Pick<RouteLocationNormalizedLoaded, 'name' | 'params' | 'path' | 'query' | 'hash'>

export function settingsSection(route: Location) {
  const direct = route.name === 'settings'
  const id = direct ? route.params.section : route.query.settings
  return sections.find(item => item.id === id) ?? (direct ? sections[0] : undefined)
}

// 站内保留原页面的路径、参数和锚点。旧链接直接访问时以首页为背景。
export function settingsLocation(route: Location, section?: SettingsSection) {
  if (route.name === 'settings') return section ? '/settings/' + section : '/'
  const query = { ...route.query }
  if (section) query.settings = section
  else delete query.settings
  return { path: route.path, query, hash: route.hash }
}
