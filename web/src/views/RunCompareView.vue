<script setup lang="ts">
import { ArrowLeftIcon } from '@lucide/vue'
import RunComparePanel from '@/components/RunComparePanel.vue'

defineProps<{ first: string; second: string }>()
</script>

<template>
  <main class="h-full overflow-y-auto bg-background text-foreground">
    <div class="mx-auto max-w-screen-2xl space-y-5 px-4 py-6 md:px-8">
      <RouterLink to="/settings/runs" class="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeftIcon class="size-4" /> 运行记录
      </RouterLink>
      <h1 class="text-xl font-semibold">运行对照</h1>
      <p v-if="first === second" class="text-sm">请返回运行记录，选择两条不同的记录。</p>
      <div v-else class="grid items-start gap-6 lg:grid-cols-2">
        <RunComparePanel v-for="id in [first, second]" :key="id" :run-id="id" />
      </div>
    </div>
  </main>
</template>
