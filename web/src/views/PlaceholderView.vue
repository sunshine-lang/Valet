<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import PageHeader from '@/components/PageHeader.vue'

const route = useRoute()
const title = computed(() => String(route.meta.title ?? ''))
</script>

<template>
  <PageHeader :title="title" />
  <div class="flex flex-1 flex-col items-center justify-center gap-2 px-6 text-center">
    <p class="text-sm font-medium">知识库还在准备</p>
    <p class="max-w-sm text-sm leading-6 text-muted-foreground">
      这里会存放可检索的资料。现在可以先在对话里上传文件。
    </p>
    <RouterLink to="/" class="mt-2 text-sm font-medium underline-offset-4 hover:underline">返回对话</RouterLink>
  </div>
</template>
