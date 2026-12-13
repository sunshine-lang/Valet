<script setup lang="ts">
import { ref, watch } from 'vue'
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog'

const props = defineProps<{ file: File; image?: string }>()
const emit = defineEmits<{ close: [] }>()
const preview = ref('')

watch(() => props.file, async (file, _, onCleanup) => {
  let active = true
  onCleanup(() => { active = false })
  if (props.image) return
  if (!file.type.startsWith('text/') && !/\.(txt|md|markdown|csv|jsonl?|ya?ml|log|xml|js|ts|py|vue|css|sql|toml|ini)$/i.test(file.name)) {
    preview.value = '此格式暂不支持本地预览，仍可作为附件发送。'
    return
  }
  preview.value = '正在读取…'
  try {
    const limit = 32 * 1024
    const text = await file.slice(0, limit).text()
    if (active) preview.value = text + (file.size > limit ? '\n\n仅预览前 32 KB' : '')
  } catch {
    if (active) preview.value = '读取失败，请重新选择文件。'
  }
}, { immediate: true })
</script>

<template>
  <Dialog :open="true" @update:open="!$event && emit('close')">
    <DialogContent class="max-h-[85dvh] min-w-0 grid-rows-[auto_minmax(0,1fr)] gap-3 sm:max-w-xl" :aria-describedby="undefined">
      <DialogTitle class="truncate pr-8 text-sm" :title="file.name">{{ file.name }}</DialogTitle>
      <img v-if="image" :src="image" :alt="file.name" class="mx-auto max-h-full min-h-0 object-contain" />
      <pre v-else class="overflow-auto whitespace-pre-wrap wrap-anywhere text-sm">{{ preview }}</pre>
    </DialogContent>
  </Dialog>
</template>
