<script setup lang="ts">
import { XIcon } from '@lucide/vue'
import { computed } from 'vue'
import type { WrittenPreview } from '@/lib/written'
import { cn } from '@/lib/utils'

const props = defineProps<{ files: WrittenPreview[]; selected: string }>()
const emit = defineEmits<{ select: [path: string]; close: [] }>()

const current = computed(() => props.files.find((file) => file.path === props.selected) ?? props.files.at(-1))
</script>

<template>
  <aside
    class="absolute inset-y-0 right-0 z-20 flex min-h-0 w-[min(100%,380px)] flex-col border-l bg-background shadow-xl lg:static lg:z-auto lg:w-[380px] lg:shadow-none"
    aria-label="本轮写出的文件"
  >
    <div class="flex h-12 shrink-0 items-center justify-between gap-3 border-b px-4">
      <div class="min-w-0">
        <div class="text-[13px] font-semibold">本轮写出的文件</div>
        <p v-if="current" class="truncate text-[11px] text-muted-foreground" :title="current.path">{{ current.path }}</p>
      </div>
      <button
        type="button"
        class="flex size-7 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
        aria-label="关闭文件预览"
        @click="emit('close')"
      >
        <XIcon class="size-4" />
      </button>
    </div>
    <div v-if="files.length > 1" class="flex shrink-0 gap-1 overflow-x-auto border-b px-3 py-2">
      <button
        v-for="file in files"
        :key="file.path"
        type="button"
        :class="cn(
          'max-w-40 truncate rounded-md px-2 py-1 text-xs',
          file.path === current?.path ? 'bg-muted text-foreground' : 'text-muted-foreground hover:bg-muted/60',
        )"
        @click="emit('select', file.path)"
      >
        {{ file.name }}
      </button>
    </div>
    <p v-if="current?.binary" class="px-4 py-6 text-sm text-muted-foreground">这个文件是二进制，先不做文本预览。</p>
    <p v-else-if="current?.pending && !current.content" class="px-4 py-6 text-sm text-muted-foreground">正在写入…</p>
    <pre
      v-else
      class="min-h-0 flex-1 overflow-auto px-4 py-3 font-mono text-[12px] leading-5 break-words whitespace-pre-wrap"
    >{{ current?.content }}</pre>
    <p v-if="current?.truncated" class="shrink-0 border-t px-4 py-2 text-[11px] text-muted-foreground">只显示前面一段。</p>
  </aside>
</template>
