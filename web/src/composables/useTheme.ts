import { createSharedComposable, useColorMode } from '@vueuse/core'

export const useTheme = createSharedComposable(() => {
  // 显示用户选择的 auto，实际应用的明暗色由 useColorMode 跟随系统更新。
  const { store: preference } = useColorMode({ storageKey: 'valet-theme', disableTransition: false })
  return { preference }
})
