<script setup lang="ts">
import { CheckIcon, ChevronDownIcon, SettingsIcon } from '@lucide/vue'
import { computed, ref } from 'vue'
import EffortSelector from '@/components/EffortSelector.vue'
import { Button } from '@/components/ui/button'
import { InputGroupButton } from '@/components/ui/input-group'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { useOpenSettings } from '@/composables/useSettings'
import { effortLabel, modelOptions, type Effort } from '@/lib/modelConfig'
import type { ProviderInfo } from '@/lib/types'

const props = defineProps<{
  provider?: ProviderInfo
  model: string
  effort: Effort
  disabled: boolean
}>()
const emit = defineEmits<{ model: [id: string]; effort: [value: Effort] }>()
const open = ref(false)
const list = ref<HTMLElement>()
const openSettings = useOpenSettings()
const options = computed(() => modelOptions(props.provider, props.model))
const label = computed(() => options.value.find(item => item.id === props.model)?.label || '选择模型')
const shortLabel = computed(() => label.value.replace(/^DeepSeek (?=V\d)/, ''))

function focusSelected(event: Event) {
  const current = list.value?.querySelector<HTMLElement>('[aria-pressed="true"]')
  if (!current) return
  event.preventDefault()
  current.focus({ preventScroll: true })
  current.scrollIntoView({ block: 'nearest' })
}

function manage() {
  open.value = false
  void openSettings('model')
}

function selectModel(id: string) {
  open.value = false
  if (id !== props.model) emit('model', id)
}

function selectEffort(value: Effort) {
  open.value = false
  if (value !== props.effort) emit('effort', value)
}
</script>

<template>
  <Popover v-model:open="open">
    <PopoverTrigger as-child>
      <InputGroupButton
        size="sm" data-settings-trigger="model" :disabled="disabled"
        class="mr-1 ml-auto h-8 min-w-0 shrink gap-1.5 rounded-lg px-1.5 text-[12.5px] font-normal text-foreground @max-[426px]:gap-1 @max-[426px]:px-1 @max-[426px]:text-xs"
        :aria-label="'模型和思考强度，' + label + '，' + effortLabel(effort)"
        :title="[provider?.name, label, '思考强度' + effortLabel(effort)].filter(Boolean).join(' · ')"
      >
        <span class="truncate @max-[426px]:hidden">{{ label }}</span>
        <span class="truncate @min-[426px]:hidden">{{ shortLabel }}</span>
        <span class="shrink-0 text-muted-foreground">{{ effortLabel(effort) }}</span>
        <ChevronDownIcon class="size-[13px] shrink-0 @max-[346px]:hidden" />
      </InputGroupButton>
    </PopoverTrigger>
    <PopoverContent
      side="top" align="end" :collision-padding="10" aria-label="模型与思考强度"
      @open-auto-focus="focusSelected"
      class="max-h-(--reka-popover-content-available-height) w-[304px] max-w-[calc(100vw-20px)] gap-1 overflow-y-auto rounded-xl p-1.5"
    >
      <div class="flex items-center justify-between gap-2 pr-1 pl-2 text-xs text-muted-foreground">
        <span class="truncate">{{ provider?.name || '当前供应商' }}</span>
        <Button type="button" size="xs" variant="ghost" @click="manage"><SettingsIcon />管理供应商</Button>
      </div>
      <div ref="list" class="max-h-[196px] min-h-10 overflow-y-auto overscroll-contain p-0.5" role="group" aria-label="默认模型">
        <Button
          v-for="item in options" :key="item.id" type="button" variant="ghost"
          class="h-8 w-full justify-between text-[13px] font-normal focus-visible:ring-inset pointer-coarse:h-11"
          :aria-pressed="item.id === model" :aria-label="item.label" :title="item.id" @click="selectModel(item.id)"
        >
          <span class="truncate">{{ item.label }}</span>
          <CheckIcon v-if="item.id === model" class="text-ring" />
        </Button>
      </div>
      <div class="border-t px-1.5 pt-2 pb-1.5">
        <EffortSelector label="思考强度 · 全局默认" :model-value="effort" @update:model-value="selectEffort" />
      </div>
    </PopoverContent>
  </Popover>
</template>
