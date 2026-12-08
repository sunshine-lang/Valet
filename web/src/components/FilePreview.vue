<script setup lang="ts">
import { XIcon } from '@lucide/vue'
import { computed } from 'vue'
import { Button } from '@/components/ui/button'
import { ScrollArea } from '@/components/ui/scroll-area'
import {
  Sheet,
  SheetClose,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import type { WrittenPreview } from '@/lib/written'

const props = defineProps<{ files: WrittenPreview[]; selected: string }>()
const emit = defineEmits<{ select: [path: string]; close: [] }>()

const current = computed(() => props.files.find((file) => file.path === props.selected) ?? props.files.at(-1))

function onOpen(value: boolean) {
  if (!value) emit('close')
}
</script>

<template>
  <Sheet :open="true" @update:open="onOpen">
    <SheetContent
      side="right"
      :show-close-button="false"
      class="w-[min(100%,380px)] gap-0 p-0 sm:max-w-[380px]"
      aria-label="本轮写出的文件"
    >
      <SheetHeader class="border-b pr-12">
        <SheetTitle class="text-[13px]">本轮写出的文件</SheetTitle>
        <SheetDescription v-if="current" class="truncate text-[11px]" :title="current.path">
          {{ current.path }}
        </SheetDescription>
      </SheetHeader>
      <SheetClose as-child>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          class="absolute top-3 right-3"
          aria-label="关闭文件预览"
        >
          <XIcon class="size-4" />
        </Button>
      </SheetClose>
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
    </SheetContent>
  </Sheet>
</template>
