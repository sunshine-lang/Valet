<script setup lang="ts">
import { useOpenSettings } from '@/composables/useSettings'
import { useSessionsStore } from '@/stores/sessions'

const sessions = useSessionsStore()
const openSettings = useOpenSettings()
</script>

<template>
  <p role="status" class="text-sm text-muted-foreground">
    {{ sessions.modelSetupMessage || '还没有模型配置。' }}
    <button type="button" data-settings-trigger="setup" class="font-medium text-foreground underline-offset-4 hover:underline" @click="openSettings('setup')">
      去配置模型
    </button>
  </p>
</template>
