<script setup lang="ts">
import { computed, defineAsyncComponent, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import AppSidebar from '@/components/AppSidebar.vue'
import { SidebarInset, SidebarProvider } from '@/components/ui/sidebar'
import { Toaster } from '@/components/ui/sonner'
import { useTheme } from '@/composables/useTheme'
import { settingsSection } from '@/lib/settings'
import { useSessionsStore } from '@/stores/sessions'

useTheme()
const SettingsView = defineAsyncComponent(() => import('@/views/SettingsView.vue'))
const route = useRoute()
const section = computed(() => settingsSection(route))
const sessions = useSessionsStore()

onMounted(() => {
  sessions.checkHealth()
  sessions.refresh()
})
</script>

<template>
  <SidebarProvider class="h-dvh min-h-0 overflow-hidden">
    <AppSidebar />
    <SidebarInset class="min-h-0 min-w-0 overflow-hidden">
      <RouterView />
    </SidebarInset>
    <SettingsView v-if="section" :section="section" />
    <Toaster position="top-center" rich-colors />
  </SidebarProvider>
</template>
