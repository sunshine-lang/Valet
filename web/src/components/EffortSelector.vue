<script setup lang="ts">
import { efforts, type Effort } from '@/lib/modelConfig'

defineProps<{ label: string; modelValue: Effort; disabled?: boolean }>()
defineEmits<{ 'update:modelValue': [effort: Effort] }>()
</script>

<template>
  <fieldset class="min-w-0" :disabled="disabled">
    <legend class="mb-1.5 text-[13px] font-medium">{{ label }}</legend>
    <div class="grid grid-cols-5 gap-0.5 rounded-[10px] bg-muted p-[3px]">
      <label
        v-for="item in efforts" :key="item.id"
        class="relative grid min-h-[31px] cursor-pointer place-items-center rounded-[7px] text-[12.5px] text-muted-foreground transition-colors hover:text-foreground has-checked:bg-background has-checked:font-medium has-checked:text-foreground has-checked:shadow-sm has-focus-visible:ring-2 has-focus-visible:ring-ring has-disabled:cursor-default has-disabled:opacity-60 pointer-coarse:min-h-10"
      >
        <input
          type="radio" name="thinking-effort" class="sr-only" :value="item.id"
          :checked="item.id === modelValue" @change="$emit('update:modelValue', item.id)"
        >
        {{ item.label }}
      </label>
    </div>
  </fieldset>
</template>
