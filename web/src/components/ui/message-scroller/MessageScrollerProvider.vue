<script setup lang="ts">
import type { MessageScrollerProviderProps } from './useMessageScroller'
import { provideMessageScroller } from './useMessageScroller'

const props = defineProps<MessageScrollerProviderProps>()

const { context } = provideMessageScroller(props)
defineExpose({ scrollToMessage: context.scrollToMessage })
</script>

<template>
  <slot />
</template>
