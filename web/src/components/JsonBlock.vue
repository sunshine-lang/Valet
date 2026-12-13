<script setup lang="ts">
import { CheckIcon, CopyIcon } from '@lucide/vue'
import { computed, onBeforeUnmount, ref } from 'vue'
import { toast } from 'vue-sonner'
import { Button } from '@/components/ui/button'
import { prettyJson } from '@/lib/format'
import { cn } from '@/lib/utils'

const props = defineProps<{ value: unknown; class?: string }>()
const text = computed(() => prettyJson(props.value))
const copied = ref(false)
let copyTimer: ReturnType<typeof setTimeout> | undefined

onBeforeUnmount(() => clearTimeout(copyTimer))

async function copy() {
  try {
    await navigator.clipboard.writeText(text.value)
    copied.value = true
    clearTimeout(copyTimer)
    copyTimer = setTimeout(() => (copied.value = false), 1500)
  } catch {
    toast.error('复制失败，请检查浏览器剪贴板权限')
  }
}
</script>

<template>
  <div class="relative min-w-0">
    <pre
      tabindex="0"
      :class="cn('max-h-80 overflow-auto rounded-lg bg-muted p-3 pr-12 font-mono text-xs leading-5 whitespace-pre-wrap wrap-anywhere focus-visible:ring-2 focus-visible:ring-ring', props.class)"
    >{{ text }}</pre>
    <Button
      type="button"
      variant="ghost"
      size="icon-sm"
      class="absolute top-1.5 right-1.5 text-muted-foreground"
      :title="copied ? '已复制' : '复制'"
      :aria-label="copied ? '已复制' : '复制'"
      @click="copy"
    >
      <CheckIcon v-if="copied" />
      <CopyIcon v-else />
    </Button>
  </div>
</template>
