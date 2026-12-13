import { onScopeDispose, ref, watch, type Ref } from 'vue'
import type { DraftFile } from '@/lib/composerState'

// 草稿只保存原文件。预览 URL 归当前输入框，切走释放，回来重新生成。
export function useDraftPreviews(files: Ref<DraftFile[]>) {
  const previews = ref(new Map<string, string>())

  function update(items: DraftFile[]) {
    for (const [key, url] of previews.value) {
      if (items.some(item => item.key === key)) continue
      URL.revokeObjectURL(url)
      previews.value.delete(key)
    }
    for (const { key, file } of items) {
      if (file.type.startsWith('image/') && !previews.value.has(key)) {
        previews.value.set(key, URL.createObjectURL(file))
      }
    }
  }

  watch(files, update, { immediate: true })
  onScopeDispose(() => update([]))
  return previews
}
