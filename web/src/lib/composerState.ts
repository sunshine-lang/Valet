export interface CatalogSkill {
  name: string
  title: string
  description: string
}

export interface DraftFile {
  key: string
  file: File
}

export interface ComposerDraft {
  text: string
  files: DraftFile[]
  skills: CatalogSkill[]
}

export function composerState(text: string, attachments: number, skills: number) {
  const hasContext = attachments > 0 || skills > 0
  return {
    hasContext,
    hasAttachments: attachments > 0,
    // 正在编辑的空白也要保护，但不能单独发送。
    hasDraft: text.length > 0 || hasContext,
    canSend: text.trim().length > 0 || hasContext,
  }
}

// 切换或挂载输入框时，父级文字和子级附件状态可能尚未同步。
export function canSuggest(text: string, draft?: { hasDraft: boolean } | null) {
  return text.length === 0 && draft?.hasDraft === false
}
