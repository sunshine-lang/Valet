<script setup lang="ts">
import { computed } from 'vue'
import { Badge, type BadgeVariants } from '@/components/ui/badge'
import { cn } from '@/lib/utils'

const props = defineProps<{ status: string; class?: string }>()

const META: Record<string, { label: string; variant: NonNullable<BadgeVariants['variant']> }> = {
  running: { label: '运行中', variant: 'info' },
  awaiting_confirmation: { label: '待确认', variant: 'warning' },
  pending: { label: '待确认', variant: 'warning' },
  completed: { label: '完成', variant: 'success' },
  ok: { label: '成功', variant: 'success' },
  approved: { label: '已批准', variant: 'success' },
  failed: { label: '失败', variant: 'danger' },
  error: { label: '报错', variant: 'danger' },
  timeout: { label: '超时', variant: 'caution' },
  blocked: { label: '已拦截', variant: 'caution' },
  cancelled: { label: '已取消', variant: 'neutral' },
  rejected: { label: '已拒绝', variant: 'neutral' },
}

const meta = computed(() => META[props.status] ?? { label: props.status, variant: 'muted' as const })
</script>

<template>
  <Badge :variant="meta.variant" :class="cn('rounded-md px-1.5 text-[11px]', props.class)">
    <span v-if="status === 'running'" class="size-1.5 animate-pulse rounded-full bg-current" />
    {{ meta.label }}
  </Badge>
</template>
