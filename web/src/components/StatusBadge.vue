<script setup lang="ts">
import { computed } from 'vue'
import { Badge, type BadgeVariants } from '@/components/ui/badge'
import { Spinner } from '@/components/ui/spinner'

const props = defineProps<{ status: string; class?: string }>()

const META: Record<string, { label: string; variant: BadgeVariants['variant'] }> = {
  running: { label: '运行中', variant: 'secondary' },
  awaiting_confirmation: { label: '待确认', variant: 'default' },
  pending: { label: '待确认', variant: 'default' },
  completed: { label: '完成', variant: 'secondary' },
  ok: { label: '成功', variant: 'secondary' },
  approved: { label: '已批准', variant: 'secondary' },
  failed: { label: '失败', variant: 'destructive' },
  error: { label: '报错', variant: 'destructive' },
  timeout: { label: '超时', variant: 'destructive' },
  blocked: { label: '已拦截', variant: 'destructive' },
  cancelled: { label: '已取消', variant: 'outline' },
  rejected: { label: '已拒绝', variant: 'outline' },
}

const meta = computed(() => META[props.status])
</script>

<template>
  <Badge as="span" :variant="meta?.variant ?? 'outline'" :class="props.class">
    <Spinner v-if="status === 'running'" aria-hidden="true" />
    {{ meta?.label ?? status }}
  </Badge>
</template>
