/** Pull the steps after 「计划：」. Without that heading, use the reply itself. */
export function extractPlan(text: string): string {
  const parts = text.split(/计划[:：]/)
  const body = (parts.length > 1 ? parts[parts.length - 1] : text).trim()
  const lines = body
    .split('\n')
    .map((line) => line.replace(/^\s*(?:[-*•]+|\d+[.)、])\s*/, '').trim())
    .filter(Boolean)
  return lines.slice(0, 6).join('\n')
}
