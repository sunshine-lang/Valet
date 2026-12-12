<script setup lang="ts">
import { BrainIcon } from '@lucide/vue'
import MarkdownText from '@/components/MarkdownText.vue'
import {
  TraceCollapsible, TraceCollapsibleContent, TraceCollapsibleTrigger,
  TraceIcon, TraceLine, TraceTitle,
} from '@/components/ui/trace'

defineProps<{ text: string; live?: boolean }>()
</script>

<template>
  <TraceCollapsible :default-open="live">
    <TraceCollapsibleTrigger>
      <TraceLine :status="live ? 'running' : undefined">
        <TraceIcon><BrainIcon /></TraceIcon>
        <TraceTitle>{{ live ? '正在思考' : '思考过程' }}</TraceTitle>
      </TraceLine>
    </TraceCollapsibleTrigger>
    <TraceCollapsibleContent>
      <MarkdownText :source="text" :streaming="live" />
    </TraceCollapsibleContent>
  </TraceCollapsible>
</template>
