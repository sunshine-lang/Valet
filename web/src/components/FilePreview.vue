<script setup lang="ts">
import { XIcon } from '@lucide/vue'
import { computed } from 'vue'
import { Button } from '@/components/ui/button'
import { ScrollArea } from '@/components/ui/scroll-area'
import { SheetHeader } from '@/components/ui/sheet'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import type { WrittenPreview } from '@/lib/written'

const props = defineProps<{ files: WrittenPreview[]; selected: string }>()
const emit = defineEmits<{ select: [path: string]; close: [] }>()

const current = computed(() => props.files.find((file) => file.path === props.selected) ?? props.files.at(-1))
</script>

<template>
  <aside
    class="absolute inset-y-0 right-0 z-20 flex min-h-0 w-[min(100%,380px)] flex-col border-l bg-background shadow-xl lg:static lg:z-auto lg:w-[380px] lg:shadow-none"
    aria-label="本轮写出的文件"
  >
    <SheetHeader class="h-12 shrink-0 flex-row items-center justify-between gap-3 border-b px-4 py-0">
      <div class="min-w-0">
        <div class="text-[13px] font-semibold">本轮写出的文件</div>
        <p v-if="current" class="truncate text-[11px] text-muted-foreground" :title="current.path">{{ current.path }}</p>
      </div>
      <Button
        type="button"
        variant="ghost"
        size="icon-sm"
        class="shrink-0"
        aria-label="关闭文件预览"
        @click="emit('close')"
      >
        <XIcon class="size-4" />
      </Button>
    </SheetHeader>
    <Tabs
      v-if="files.length > 1 && current"
      :model-value="current.path"
      class="gap-0"
      @update:model-value="(value) => emit('select', String(value))"
    >
      <div class="overflow-x-auto border-b px-3 py-2">
        <TabsList class="h-auto w-max">
          <TabsTrigger
            v-for="file in files"
            :key="file.path"
            :value="file.path"
            class="max-w-40 flex-none truncate"
          >
            {{ file.name }}
          </TabsTrigger>
        </TabsList>
      </div>
    </Tabs>
    <ScrollArea class="min-h-0 flex-1">
      <p v-if="current?.binary" class="px-4 py-6 text-sm text-muted-foreground">这个文件是二进制，先不做文本预览。</p>
      <p v-else-if="current?.pending && !current.content" class="px-4 py-6 text-sm text-muted-foreground">正在写入…</p>
      <pre
        v-else
        class="px-4 py-3 font-mono text-[12px] leading-5 break-words whitespace-pre-wrap"
      >{{ current?.content }}</pre>
    </ScrollArea>
    <p v-if="current?.truncated" class="shrink-0 border-t px-4 py-2 text-[11px] text-muted-foreground">只显示前面一段。</p>
  </aside>
</template>
