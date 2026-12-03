import type { WrittenFile } from './types'

const WRITE_TOOLS = new Set(['write_file', 'edit_file', 'str_replace'])
const FAILED = new Set(['error', 'rejected', 'cancelled', 'timeout', 'blocked'])
export const PREVIEW_LIMIT = 20_000

export interface WrittenPreview extends WrittenFile {
  pending: boolean
}

export interface WriteCall {
  name: string
  arguments: string
  status?: string
  result?: string
}

function argsOf(raw: string): Record<string, unknown> | null {
  try {
    const parsed = JSON.parse(raw)
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : null
  } catch {
    return null
  }
}

function textArg(args: Record<string, unknown>, key: string) {
  const value = args[key]
  return typeof value === 'string' ? value : ''
}

export function fileName(path: string) {
  const clean = path.replace(/\/+$/, '')
  return clean.split('/').pop() || path
}

function failed(call: WriteCall) {
  if (call.status && FAILED.has(call.status)) return true
  if (!call.result) return false
  if (call.result.startsWith('Error') || call.result.startsWith('此工具已关闭')) return true
  try {
    const parsed = JSON.parse(call.result)
    return Boolean(parsed && typeof parsed === 'object' && 'error' in parsed)
  } catch {
    return false
  }
}

export function previewsFromCalls(calls: WriteCall[]): WrittenPreview[] {
  const out: WrittenPreview[] = []
  const index = new Map<string, number>()
  for (const call of calls) {
    if (!WRITE_TOOLS.has(call.name) || failed(call)) continue
    const args = argsOf(call.arguments)
    if (!args) continue
    const path = textArg(args, 'file_path') || textArg(args, 'path')
    if (!path) continue
    const draft = call.name === 'write_file' ? textArg(args, 'content') : ''
    const content = draft.length > PREVIEW_LIMIT ? draft.slice(0, PREVIEW_LIMIT) : draft
    const item: WrittenPreview = {
      path,
      name: fileName(path),
      content,
      encoding: 'utf-8',
      truncated: draft.length > PREVIEW_LIMIT,
      binary: false,
      pending: !call.result && call.status !== 'ok',
    }
    const existing = index.get(path)
    if (existing == null) {
      index.set(path, out.length)
      out.push(item)
      continue
    }
    const previous = out[existing]!
    if (call.name === 'write_file') out[existing] = item
    else out[existing] = { ...previous, pending: item.pending && !previous.content }
  }
  return out
}

export function mergePreviews(local: WrittenPreview[], remote: WrittenFile[]): WrittenPreview[] {
  const saved = new Map(remote.map((file) => [file.path, file]))
  const paths = local.map((file) => file.path)
  for (const file of remote) if (!paths.includes(file.path)) paths.push(file.path)
  return paths.flatMap((path) => {
    const draft = local.find((file) => file.path === path)
    const stored = saved.get(path)
    const file: WrittenPreview = stored
      ? { ...stored, pending: false, name: stored.name || draft?.name || fileName(path) }
      : draft!
    return file.content || file.binary || file.pending ? [file] : []
  })
}
