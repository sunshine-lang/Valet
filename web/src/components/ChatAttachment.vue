<script setup lang="ts">
import { DownloadIcon, FileTextIcon } from '@lucide/vue'
import { computed } from 'vue'
import FileName from '@/components/FileName.vue'
import {
  Attachment,
  AttachmentContent,
  AttachmentDescription,
  AttachmentMedia,
  AttachmentTitle,
  AttachmentTrigger,
} from '@/components/ui/attachment'
import type { Attachment as Upload, WorkspaceFile } from '@/lib/types'

const props = defineProps<{ file: File | Upload | WorkspaceFile; downloadUrl?: string }>()
const href = computed(() => props.downloadUrl ?? ('url' in props.file ? props.file.url : undefined))
const image = computed(() => 'kind' in props.file && props.file.kind === 'image')
const size = computed(() => {
  const bytes = props.file.size
  if (bytes < 1024) return bytes + ' B'
  if (bytes < 1024 ** 2) return Math.ceil(bytes / 1024) + ' KB'
  return (bytes / 1024 ** 2).toFixed(1) + ' MB'
})
</script>

<template>
  <Attachment size="sm" class="w-52 min-w-0">
    <AttachmentMedia :variant="image ? 'image' : 'icon'">
      <img v-if="image" :src="href" alt="" />
      <DownloadIcon v-else-if="downloadUrl" />
      <FileTextIcon v-else />
    </AttachmentMedia>
    <AttachmentContent>
      <AttachmentTitle><FileName :name="file.name" /></AttachmentTitle>
      <AttachmentDescription>{{ size }}</AttachmentDescription>
    </AttachmentContent>
    <AttachmentTrigger v-if="href" as-child>
      <a
        :href="href"
        :aria-label="(image ? '查看图片 ' : '下载 ') + file.name"
        :title="file.name"
        :target="image ? '_blank' : undefined"
        rel="noopener noreferrer"
        :download="image ? undefined : file.name"
      />
    </AttachmentTrigger>
  </Attachment>
</template>
