import { readFile } from 'node:fs/promises'
import { acceptHMRUpdate, createPinia, defineStore, setActivePinia } from 'pinia'
import ts from 'typescript'
import { computed, ref } from 'vue'
import { composerState } from '../src/lib/composerState.ts'

export const source = await readFile(new URL('../src/stores/chat.ts', import.meta.url), 'utf8')

// 使用真实 Pinia，按用例替换网络和追踪依赖。
export function loadStore(code, hot, overrides = {}) {
  const dependencies = {
    acceptHMRUpdate,
    defineStore,
    computed,
    composerState,
    ref,
    hot,
    toast: { error() {} },
    api: {
      async updateMessageFeedback(messageId, feedback) {
        return { message_id: messageId, feedback }
      },
    },
    ApiError: class extends Error {},
    useSessionsStore: () => ({}),
    useTraceStore: () => ({}),
    ...overrides,
  }
  const prepared = code
    .replace(/^import .*\n/gm, '')
    .replace('export const useChatStore', 'const useChatStore')
    .replaceAll('import.meta.hot', 'hot')
  const compiled = ts.transpileModule(prepared, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext },
  }).outputText
  return new Function(...Object.keys(dependencies), `${compiled}\nreturn useChatStore;`)(
    ...Object.values(dependencies),
  )
}

export function store(api, extra = {}) {
  setActivePinia(createPinia())
  return loadStore(source, undefined, {
    api: { async listFiles() { return { files: [] } }, ...api },
    useSessionsStore: () => ({ refresh() {}, refreshUsage() {} }),
    useTraceStore: () => ({ upsertRun() {}, upsertStep() {} }),
    ...extra,
  })()
}

// 只替换网络，实际解析项目的 JSON 回执和 SSE。
const transport = await readFile(new URL('../src/lib/api.ts', import.meta.url), 'utf8')
const compiled = ts.transpileModule(transport, { compilerOptions: {
  target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext,
} }).outputText.replace(/^export /gm, '')
export const withFetch = (fetch) => new Function('fetch', compiled + '\nreturn {api, ApiError}')(fetch)
