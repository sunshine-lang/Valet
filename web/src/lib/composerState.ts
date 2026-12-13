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

export const maxSkills = 8

// 只消费末尾单独输入的命令。URL 和多段文件路径仍可按 Enter 直接发送。
export function skillCommand(text: string) {
  const match = /(?:^|\s)\/([^\s/]*)$/u.exec(text)
  if (!match) return null
  const query = match[1] ?? ''
  return { before: text.slice(0, -query.length - 1), query }
}

export function fileIssue(file: File, count: number, allowImages: boolean) {
  if (count >= 4) return '一次最多添加 4 个文件'
  if (!file.size) return file.name + ' 是空文件'
  if (file.size > 8 * 1024 * 1024) return file.name + ' 超过 8 MB'
  if (Array.from(file.name).length > 200) return '文件名不能超过 200 个字符'
  if (!allowImages && (file.type.startsWith('image/') || /\.(png|jpe?g|webp|gif)$/i.test(file.name))) {
    return '当前模型不支持图片，请更换模型或移除图片'
  }
  return ''
}

export function draftIssue(text: string, files: DraftFile[], skills: CatalogSkill[], catalog: CatalogSkill[], allowImages: boolean) {
  if (Array.from(text.trim()).length > 8000) return '正文不能超过 8000 个字符，请分段发送'
  if (skills.length > maxSkills) return '一次最多选择 8 个技能'
  const missing = skills.find(selected => !catalog.some(skill => skill.name === selected.name))
  if (missing) return '技能「' + missing.title + '」不可用，请移除或重新安装'
  for (const [index, item] of files.entries()) {
    const issue = fileIssue(item.file, index, allowImages)
    if (issue) return issue
  }
  return ''
}
