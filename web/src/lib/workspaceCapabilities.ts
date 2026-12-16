// 新标签页里尚未接通的入口。卡片必须显示真实状态和具体限制，不能只是可点击的空壳。

export type CapabilityId = 'chat' | 'diff' | 'terminal' | 'page'

export interface WorkspaceCapability {
  id: CapabilityId
  label: string
  status: 'pending' | 'unavailable'
  statusLabel: string
  reason: string
}

export const SEARCH_UNAVAILABLE = '文件查找与网页预览尚未接入：当前不会打开文件或访问网址。'

export const WORKSPACE_CAPABILITIES: WorkspaceCapability[] = [
  {
    id: 'chat',
    label: '侧边聊天',
    status: 'pending',
    statusLabel: '待接入',
    reason: '侧边聊天尚未接入：需要独立执行、取消与审批范围，后续节点单独提供。',
  },
  {
    id: 'diff',
    label: '变更',
    status: 'pending',
    statusLabel: '待接入',
    reason: '变更对比尚未接入：需要在写入前后捕获同一运行的版本与路径。',
  },
  {
    id: 'terminal',
    label: '终端',
    status: 'unavailable',
    statusLabel: '未接入',
    reason: '当前部署没有交互式终端：后端进程工具在主机上运行，不能直接作为用户终端，也不会模拟命令输出。',
  },
  {
    id: 'page',
    label: '页面',
    status: 'unavailable',
    statusLabel: '未接入',
    reason: '当前部署没有实时浏览器：无法打开可交互网页，静态网页预览将在后续节点单独提供。',
  },
]
