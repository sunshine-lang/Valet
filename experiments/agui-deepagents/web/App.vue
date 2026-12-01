<script setup>
import { markRaw } from 'vue'
import { HttpAgent } from '@ag-ui/client'
import { CopilotKitProvider } from '@copilotkit/vue/v2'
import LabChat from './LabChat.vue'

const agents = { lab: markRaw(new HttpAgent({
  url: '/api/agent',
  fetch: (url, init) => {
    const headers = new Headers(init.headers)
    headers.set('X-Valet-Time-Zone', Intl.DateTimeFormat().resolvedOptions().timeZone)
    return fetch(url, { ...init, headers })
  },
})) }
</script>
<template>
  <CopilotKitProvider :self-managed-agents="agents" :enable-inspector="false">
    <LabChat />
  </CopilotKitProvider>
</template>
