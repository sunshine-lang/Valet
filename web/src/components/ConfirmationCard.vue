<script setup lang="ts">
import { ShieldQuestionIcon } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import { Item, ItemActions, ItemContent, ItemDescription, ItemMedia, ItemTitle } from '@/components/ui/item'
import type { PendingConfirmation } from '@/lib/types'
import { useSessionsStore } from '@/stores/sessions'

defineProps<{ pending: PendingConfirmation; disabled?: boolean }>()
const sessions = useSessionsStore()
const emit = defineEmits<{ decide: [choice: 'once' | 'session' | 'reject', stepId: string] }>()

const actionLabel: Record<string, string> = {
  read: '读取项目外的文件',
  write: '修改项目外的文件',
  network: '联网',
  command: '运行命令',
}

function display(v: unknown) {
  return typeof v === 'string' ? v : JSON.stringify(v)
}
</script>

<template>
  <Item variant="outline" size="sm" role="group" aria-label="需要你的确认" class="min-w-0 gap-y-3 rounded-2xl bg-muted/40">
    <ItemMedia variant="icon"><ShieldQuestionIcon /></ItemMedia>
    <ItemContent class="min-w-0">
      <ItemTitle class="line-clamp-none flex-wrap">
        {{ pending.action && actionLabel[pending.action] ? '允许' + actionLabel[pending.action] + '吗？' : '需要你的确认' }}
        <span class="font-mono text-xs wrap-anywhere text-muted-foreground">{{ pending.tool_name }}</span>
      </ItemTitle>
      <ItemDescription class="line-clamp-none wrap-anywhere">
        {{ pending.reason || `${sessions.agentName} 想调用 ${pending.tool_name}` }}
      </ItemDescription>
    </ItemContent>
    <dl
      v-if="pending.arguments && Object.keys(pending.arguments).length"
      class="grid max-h-64 min-w-0 basis-full grid-cols-[minmax(0,1fr)_minmax(0,3fr)] gap-x-3 gap-y-1.5 overflow-auto py-1 font-mono text-xs leading-5 wrap-anywhere"
    >
      <template v-for="(value, key) in pending.arguments" :key="key">
        <dt class="text-muted-foreground">{{ key }}</dt>
        <dd class="whitespace-pre-wrap">{{ display(value) }}</dd>
      </template>
    </dl>
    <p v-if="pending.action" class="basis-full text-xs leading-5 text-muted-foreground">
      选择“本对话允许”后，此对话中同类操作将不再逐次询问。
    </p>
    <ItemActions class="min-w-0 basis-full flex-wrap justify-end">
      <Button type="button" size="sm" variant="outline" :disabled="disabled" @click="emit('decide', 'reject', pending.step_id)">
        拒绝
      </Button>
      <Button
        v-if="pending.action"
        type="button"
        size="sm"
        variant="outline"
        class="h-auto min-h-8 max-w-full whitespace-normal wrap-anywhere"
        :disabled="disabled"
        @click="emit('decide', 'session', pending.step_id)"
      >
        本对话允许
      </Button>
      <Button type="button" size="sm" :disabled="disabled" @click="emit('decide', 'once', pending.step_id)">
        本次允许
      </Button>
    </ItemActions>
  </Item>
</template>
