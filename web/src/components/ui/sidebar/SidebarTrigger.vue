<script setup lang="ts">
import type { HTMLAttributes } from 'vue'
import { nextTick } from 'vue'

import { PanelLeftIcon } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import { useSidebar } from './utils'

const props = defineProps<{
  class?: HTMLAttributes['class']
}>()

const { isMobile, toggleSidebar } = useSidebar()

async function toggle(event: MouseEvent) {
  const wrapper = (event.currentTarget as HTMLElement).closest('[data-slot="sidebar-wrapper"]')
  toggleSidebar()
  // 移动端由 Sheet 处理焦点。桌面端切换后原按钮会隐藏或卸载。
  if (isMobile.value || !wrapper) return
  await nextTick()
  wrapper.querySelector<HTMLElement>('[data-sidebar="trigger"]:not([inert] *)')?.focus({ preventScroll: true })
}
</script>

<template>
  <Button
    data-sidebar="trigger"
    data-slot="sidebar-trigger"
    variant="ghost"
    size="icon-sm"
    :class="props.class"
    @click="toggle"
  >
    <PanelLeftIcon />
    <span class="sr-only">切换侧栏</span>
  </Button>
</template>
