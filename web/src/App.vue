<script setup lang="ts">
import { onMounted } from 'vue'
import AppSidebar from '@/components/AppSidebar.vue'
import { SidebarInset, SidebarProvider } from '@/components/ui/sidebar'
import { Toaster } from '@/components/ui/sonner'
import { useTheme } from '@/composables/useTheme'
import { useSessionsStore } from '@/stores/sessions'

useTheme()
const sessions = useSessionsStore()

onMounted(() => {
  sessions.checkHealth()
  sessions.refresh()
  sessions.refreshUsage()
})
</script>

<template>
  <SidebarProvider class="h-dvh min-h-0 overflow-hidden">
    <AppSidebar />
    <SidebarInset class="min-h-0 min-w-0 overflow-hidden">
      <RouterView />
    </SidebarInset>
    <Toaster position="top-center" rich-colors />
  </SidebarProvider>
</template>
