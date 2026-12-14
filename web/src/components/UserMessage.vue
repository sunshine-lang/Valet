<script setup lang="ts">
import { BlocksIcon } from '@lucide/vue'
import ChatAttachment from '@/components/ChatAttachment.vue'
import { Badge } from '@/components/ui/badge'
import { Bubble, BubbleContent } from '@/components/ui/bubble'
import { Message, MessageContent, MessageFooter } from '@/components/ui/message'
import type { Attachment } from '@/lib/types'

defineProps<{
  text: string
  files?: (Attachment | File)[] | null
  skills?: string[] | null
  skillTitles: Map<string, string>
}>()
</script>

<template>
  <Message align="end" aria-label="用户消息">
    <MessageContent class="items-end gap-1.5">
      <div v-if="files?.length" class="flex max-w-full flex-wrap justify-end gap-2">
        <ChatAttachment v-for="(file, index) in files" :key="index" :file="file" />
      </div>
      <div v-if="skills?.length" class="flex max-w-full flex-wrap justify-end gap-1.5">
        <Badge v-for="skill in skills" :key="skill" variant="outline" class="max-w-full">
          <BlocksIcon /><span class="truncate">{{ skillTitles.get(skill) ?? skill }}</span>
        </Badge>
      </div>
      <Bubble v-if="text" align="end" variant="muted" class="max-w-[87%]">
        <BubbleContent class="rounded-2xl rounded-br-sm px-3.5 py-2.5 text-[14.5px] leading-[1.65] whitespace-pre-wrap wrap-anywhere">{{ text }}</BubbleContent>
      </Bubble>
      <MessageFooter v-if="$slots.default" class="flex-wrap gap-2 px-0">
        <slot />
      </MessageFooter>
    </MessageContent>
  </Message>
</template>
