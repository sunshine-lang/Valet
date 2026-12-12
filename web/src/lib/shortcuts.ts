type KeyPress = Pick<KeyboardEvent, 'key' | 'isComposing' | 'keyCode' | 'defaultPrevented'
  | 'altKey' | 'metaKey' | 'ctrlKey' | 'shiftKey' | 'repeat'>

export const keys = {
  newChat: 'K', sidebar: 'B', submit: 'Enter', skills: '/', up: 'ArrowUp', down: 'ArrowDown', close: 'Escape',
} as const

export function composing(event: KeyPress) {
  // 部分输入法在确认候选词时已结束 composition，但仍报告 229。
  return event.isComposing || event.keyCode === 229
}

export function workspaceShortcut(event: KeyPress) {
  if (composing(event) || event.defaultPrevented || event.altKey || event.shiftKey
      || event.ctrlKey === event.metaKey) return
  const key = event.key.toUpperCase()
  if (key === keys.newChat) return 'newChat'
  if (key === keys.sidebar) return 'sidebar'
}

export function composerShortcut(event: KeyPress, picking: boolean) {
  if (composing(event) || event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return
  if (picking) {
    if (event.key === keys.close) return 'close'
    if (event.key === keys.down) return 'next'
    if (event.key === keys.up) return 'previous'
    if (event.key === keys.submit) return 'choose'
  }
  if (event.key === keys.submit) return 'send'
}
