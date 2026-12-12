<script setup lang="ts">
import { keys } from '@/lib/shortcuts'

const command = (key: string) => ['⌘', key, '或', 'Ctrl', key]
const shortcuts = [
  { label: '新对话', keys: command(keys.newChat) },
  { label: '发送消息', keys: [keys.submit] },
  { label: '输入换行', keys: ['Shift', keys.submit] },
  { label: '选择技能', keys: [keys.skills, '↑', '↓', keys.submit] },
  { label: '切换侧栏', keys: command(keys.sidebar) },
  { label: '关闭菜单或弹窗', keys: ['Esc'] },
]
</script>

<template>
  <dl class="mt-2.5 divide-y text-[13.5px] text-sidebar-foreground max-[610px]:text-[13px]">
    <div v-for="item in shortcuts" :key="item.label" class="flex min-h-[50px] items-center justify-between gap-2 py-2">
      <dt>{{ item.label }}</dt>
      <dd class="flex shrink-0 items-center gap-[5px] max-[610px]:gap-[3px]">
        <template v-for="(key, index) in item.keys" :key="index">
          <span v-if="key === '或'" class="mx-0.5 text-xs text-muted-foreground">{{ key }}</span>
          <kbd v-else>{{ key }}</kbd>
        </template>
      </dd>
    </div>
  </dl>
</template>

<style scoped>
kbd {
  display: grid;
  place-items: center;
  min-width: 25px;
  height: 25px;
  padding: 0 7px;
  font: 500 12px/1 var(--font-mono);
  border-radius: 6px;
  border: 1px solid var(--input);
  box-shadow: 0 1px var(--input);
  background: var(--muted);
}

@media (max-width: 610px) {
  kbd { padding: 0 5px; min-width: 23px; }
}
</style>
