<script setup lang="ts">
import { ArrowLeftIcon } from '@lucide/vue'
import ManagementPage from '@/components/ManagementPage.vue'
import { Button } from '@/components/ui/button'
import RunComparePanel from '@/components/RunComparePanel.vue'

defineProps<{ first: string; second: string }>()
</script>

<template>
  <ManagementPage title="运行对照" wide>
    <template #actions>
      <Button variant="ghost" as-child>
        <RouterLink to="/settings/runs"><ArrowLeftIcon />运行记录</RouterLink>
      </Button>
    </template>
    <p v-if="first === second" class="text-sm">请返回运行记录，选择两条不同的记录。</p>
    <div v-else class="grid min-w-0 items-start gap-6 xl:grid-cols-2">
      <RunComparePanel v-for="id in [first, second]" :key="id" :run-id="id" />
    </div>
  </ManagementPage>
</template>
