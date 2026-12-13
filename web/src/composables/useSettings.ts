import { useRoute, useRouter } from 'vue-router'
import { settingsLocation, type SettingsTrigger } from '@/lib/settings'

export function useOpenSettings() {
  const route = useRoute()
  const router = useRouter()
  return (trigger: SettingsTrigger) => {
    const location = settingsLocation(route, trigger === 'account' ? 'appearance' : 'model')
    if (typeof location === 'string') return router.replace(location)
    return router.push({ ...location, state: { settingsTrigger: trigger, settingsOrigin: route.fullPath } })
  }
}
