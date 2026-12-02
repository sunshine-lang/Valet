<script setup lang="ts">
import { useSessionsStore } from '@/stores/sessions'

const sessions = useSessionsStore()
</script>

<template>
  <p role="status" class="text-sm text-muted-foreground">
    {{ sessions.modelSetupMessage || '还没有模型配置。' }}
    <RouterLink to="/settings/model" class="font-medium text-foreground underline-offset-4 hover:underline">
      去配置模型
    </RouterLink>
  </p>
</template>
