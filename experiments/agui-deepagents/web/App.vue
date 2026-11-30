<script setup>
import { markRaw } from 'vue'
import { HttpAgent } from '@ag-ui/client'
import { CopilotKitProvider } from '@copilotkit/vue/v2'
import LabChat from './LabChat.vue'

const agents = { lab: markRaw(new HttpAgent({ url: '/api/agent' })) }
</script>
<template>
  <CopilotKitProvider :self-managed-agents="agents" :enable-inspector="false">
    <LabChat />
  </CopilotKitProvider>
</template>
