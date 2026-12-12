import { computed, onScopeDispose, ref } from 'vue'

export type ConnectionNotice = { kind: 'pending' | 'success' | 'error'; message: string }

export function useConnectionTest() {
  const notice = ref<ConnectionNotice>()
  const testing = computed(() => notice.value?.kind === 'pending')
  let current: AbortController | undefined

  function invalidate() {
    current?.abort()
    current = undefined
    notice.value = undefined
  }
  onScopeDispose(invalidate)

  async function test(request: (signal: AbortSignal) => Promise<{ ok: boolean }>) {
    if (testing.value) return
    const controller = new AbortController()
    current = controller
    notice.value = { kind: 'pending', message: '正在测试连接…' }
    try {
      const result = await request(controller.signal)
      if (controller.signal.aborted) return
      notice.value = result.ok
        ? { kind: 'success', message: '连接测试通过，未执行保存' }
        : { kind: 'error', message: '连接失败，请检查接口地址和模型' }
    } catch (error) {
      if (controller.signal.aborted) return
      notice.value = { kind: 'error', message: error instanceof Error ? error.message : '连接失败，请重试' }
    } finally {
      if (current === controller) current = undefined
    }
  }
  return { notice, testing, test, invalidate }
}
