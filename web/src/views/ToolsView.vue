<script setup lang="ts">
import { ChevronDownIcon, ShieldCheckIcon, TimerIcon } from '@lucide/vue'
import { onMounted, ref } from 'vue'
import { Button } from '@/components/ui/button'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { Switch } from '@/components/ui/switch'
import { api } from '@/lib/api'
import type { JsonSchema, ToolInfo } from '@/lib/types'

const props = defineProps<{ enabled: string[]; saving: boolean }>()
const emit = defineEmits<{ change: [tools: string[]] }>()
const tools = ref<ToolInfo[]>([])
const loading = ref(true)
const loadFailed = ref(false)

async function load() {
  loading.value = true
  loadFailed.value = false
  try {
    tools.value = await api.listTools()
  } catch {
    loadFailed.value = true
  } finally {
    loading.value = false
  }
}

onMounted(load)

function toggle(name: string, on: boolean) {
  const enabled = new Set(props.enabled)
  if (on) enabled.add(name)
  else enabled.delete(name)
  emit('change', tools.value.map((tool) => tool.name).filter((id) => enabled.has(id)))
}

function typeOf(p: JsonSchema & { enum?: unknown[] }) {
  if (p.enum) return p.enum.map((v) => JSON.stringify(v)).join(' | ')
  return p.type ?? 'any'
}

function constraints(p: Record<string, unknown>) {
  const parts: string[] = []
  if (p.minimum !== undefined) parts.push(`≥ ${p.minimum}`)
  if (p.maximum !== undefined) parts.push(`≤ ${p.maximum}`)
  if (p.minLength !== undefined) parts.push(`长度 ≥ ${p.minLength}`)
  if (p.maxLength !== undefined) parts.push(`长度 ≤ ${p.maxLength}`)
  if (p.default !== undefined) parts.push(`默认 ${JSON.stringify(p.default)}`)
  return parts.join('，')
}
</script>

<template>
  <section class="min-w-0 space-y-6">
    <div>
      <h2 class="text-sm font-medium">可用工具</h2>
      <p class="mt-1 text-xs leading-5 text-muted-foreground">
        开关即时生效。文件工具可访问项目目录，项目外访问由权限设置控制。
      </p>
    </div>
    <p v-if="loading" role="status" class="text-sm text-muted-foreground">加载中…</p>
    <div v-else-if="loadFailed" role="alert" class="flex items-center gap-3">
      <p class="text-sm text-destructive">工具加载失败</p>
      <Button variant="outline" @click="load">重试</Button>
    </div>
    <p v-else-if="!tools.length" class="text-sm text-muted-foreground">暂无可用工具</p>
    <div v-else class="divide-y rounded-xl border">
      <article v-for="tool in tools" :key="tool.name" class="space-y-3 p-4 sm:p-6">
        <div class="flex items-start justify-between gap-4">
          <div class="min-w-0 space-y-1.5 wrap-anywhere">
            <h3 class="font-mono text-sm font-medium">{{ tool.name }}</h3>
            <p class="text-sm leading-6 text-muted-foreground">{{ tool.description }}</p>
          </div>
          <Switch
            :aria-label="tool.name"
            :model-value="enabled.includes(tool.name)"
            :disabled="saving"
            @update:model-value="(on) => toggle(tool.name, on === true)"
          />
        </div>
        <div class="flex flex-wrap items-center gap-x-4 gap-y-2 text-xs text-muted-foreground">
          <span class="inline-flex items-center gap-1"><TimerIcon class="size-3.5" />超时 {{ tool.timeout_s }} 秒</span>
          <span v-if="tool.requires_confirmation" class="inline-flex items-center gap-1">
            <ShieldCheckIcon class="size-3.5" />执行前需用户确认
          </span>
          <span v-if="tool.probes" class="wrap-anywhere">{{ tool.example ? `示例：${tool.probes}` : tool.probes }}</span>
        </div>
        <Collapsible v-if="Object.keys(tool.parameters.properties ?? {}).length">
          <CollapsibleTrigger class="inline-flex items-center gap-1 text-xs font-medium [&[data-state=open]>svg]:rotate-180">
            参数说明 <ChevronDownIcon class="size-3.5" />
          </CollapsibleTrigger>
          <CollapsibleContent>
            <div class="mt-3 overflow-x-auto">
              <table class="w-full min-w-xl text-left text-sm wrap-anywhere">
                <thead class="text-xs text-muted-foreground">
                  <tr class="border-b">
                    <th class="py-2 pr-4 font-medium">参数</th>
                    <th class="py-2 pr-4 font-medium">类型</th>
                    <th class="py-2 pr-4 font-medium">说明</th>
                    <th class="py-2 font-medium">约束</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="(p, name) in tool.parameters.properties" :key="name" class="border-b last:border-0">
                    <td class="py-2 pr-4 font-mono text-xs">
                      {{ name }}<span v-if="tool.parameters.required?.includes(String(name))" class="text-destructive">*</span>
                    </td>
                    <td class="py-2 pr-4 font-mono text-xs text-muted-foreground">{{ typeOf(p) }}</td>
                    <td class="py-2 pr-4">{{ p.description }}</td>
                    <td class="py-2 text-xs text-muted-foreground">{{ constraints(p) }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </CollapsibleContent>
        </Collapsible>
      </article>
    </div>
  </section>
</template>
