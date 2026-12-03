/** The @token being typed at the caret, or null when the caret is not in one. */
export function mentionQuery(value: string, cursor: number): string | null {
  const before = value.slice(0, Math.max(0, cursor))
  const match = before.match(/(^|\s)@([^\s@]*)$/)
  return match ? match[2] : null
}

/** Remove the @token at the caret. The chosen path is kept as a chip, not in the text. */
export function applyMention(value: string, cursor: number) {
  const safe = Math.max(0, cursor)
  const before = value.slice(0, safe)
  const match = before.match(/(^|\s)@([^\s@]*)$/)
  if (!match) return { text: value, cursor: safe }
  const start = before.length - match[0].length + match[1].length
  return { text: value.slice(0, start) + value.slice(safe), cursor: start }
}
