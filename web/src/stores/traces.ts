import { defineStore } from 'pinia'
import { reactive } from 'vue'
import { api } from '@/lib/api'
import type { Run, Step } from '@/lib/types'

export interface RunTrace {
  run: Run
  steps: Step[]
}

/** 运行与步骤的缓存：流式事件实时写入，追踪面板和运行详情页从这里读。 */
export const useTraceStore = defineStore('traces', () => {
  const traces = reactive<Record<string, RunTrace>>({})
  const requests = new Map<string, symbol>()

  function upsertRun(run: Run) {
    const existing = traces[run.id]
    if (existing) {
      existing.run = { ...existing.run, ...run, config_snapshot: run.config_snapshot ?? existing.run.config_snapshot }
    } else {
      traces[run.id] = { run, steps: [] }
    }
  }

  function upsertStep(step: Step) {
    const trace = traces[step.run_id]
    if (!trace) return
    const i = trace.steps.findIndex((s) => s.id === step.id)
    if (i >= 0) trace.steps[i] = step
    else {
      trace.steps.push(step)
      trace.steps.sort((a, b) => a.seq - b.seq)
    }
  }

  async function load(runId: string, sessionId?: string): Promise<RunTrace> {
    const request = Symbol()
    requests.set(runId, request)
    const original = traces[runId]?.run
    const previous = new Map(traces[runId]?.steps.map(step => [step.id, step]))
    try {
      const { run, steps } = await api.getRun(runId)
      if (run.id !== runId || (sessionId && run.session_id !== sessionId) ||
          steps.some(step => step.run_id !== runId)) throw new Error('运行详情与当前选择不符')
      const current = traces[runId]
      if (requests.get(runId) !== request) {
        if (current) return current
        throw new Error('详情请求已更新')
      }
      // 实时事件用新对象替换运行或步骤。迟到的查询只补历史，不回滚这些更新。
      const merged = new Map(steps.map(step => [step.id, step]))
      for (const step of current?.steps ?? []) {
        if (previous.get(step.id) !== step) merged.set(step.id, step)
      }
      if (!current || current.run === original) upsertRun(run)
      const trace = traces[runId]!
      trace.steps = [...merged.values()].sort((a, b) => a.seq - b.seq)
      return trace
    } finally {
      if (requests.get(runId) === request) requests.delete(runId)
    }
  }

  return { traces, upsertRun, upsertStep, load }
})
