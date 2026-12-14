<script setup lang="ts">
import { computed } from 'vue'
import { toast } from 'vue-sonner'
import { renderMarkdown } from '@/lib/markdown'

const props = defineProps<{ source: string; streaming?: boolean }>()
const html = computed(() => renderMarkdown(props.source))

async function copyCode(event: MouseEvent) {
  if (!(event.target instanceof Element)) return
  const button = event.target.closest('button[data-copy-code]')
  const code = button?.closest('.md-code')?.querySelector('pre code')
  if (!code) return
  try {
    await navigator.clipboard.writeText(code.textContent ?? '')
    toast.success('代码已复制')
  } catch {
    toast.error('复制失败，请检查浏览器剪贴板权限')
  }
}
</script>

<template>
  <div
    class="markdown-body"
    :class="{ 'is-streaming': streaming }"
    :aria-busy="streaming"
    @click="copyCode"
    v-html="html"
  />
</template>

<style scoped>
.markdown-body {
  min-width: 0;
  font-size: 14.5px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}
.markdown-body :deep(> * + *) {
  margin-top: 0.9em;
}
.markdown-body :deep(ul),
.markdown-body :deep(ol) {
  padding-inline-start: 1.4em;
}
.markdown-body :deep(ul) {
  list-style: disc;
}
.markdown-body :deep(ol) {
  list-style: decimal;
}
.markdown-body :deep(li::marker) {
  color: var(--muted-foreground);
}
.markdown-body :deep(li + li),
.markdown-body :deep(li > * + *),
.markdown-body :deep(blockquote > * + *) {
  margin-top: 0.25em;
}
.markdown-body :deep(strong) {
  font-weight: 600;
}
.markdown-body :deep(a) {
  text-decoration: underline;
  text-underline-offset: 0.2em;
  text-decoration-color: var(--muted-foreground);
}
.markdown-body :deep(a:hover) {
  text-decoration-color: currentColor;
}
.markdown-body :deep(img) {
  max-width: 100%;
  border-radius: var(--radius);
}
.markdown-body :deep(code) {
  border-radius: var(--radius-sm);
  background: var(--muted);
  padding: 0.15em 0.35em;
  font-family: var(--font-mono);
  font-size: 0.9em;
}
.markdown-body :deep(.md-code),
.markdown-body :deep(.md-table) {
  max-width: 100%;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  overflow: hidden;
}
.markdown-body :deep(.md-code) {
  background: color-mix(in oklab, var(--muted) 60%, transparent);
}
.markdown-body :deep(.md-code-header) {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
  padding: 0.25rem 0.5rem 0.25rem 1rem;
  border-bottom: 1px solid var(--border);
  font-size: 0.75rem;
  line-height: 1rem;
  color: var(--muted-foreground);
}
.markdown-body :deep(.md-code-header span) {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-family: var(--font-mono);
}
.markdown-body :deep([data-copy-code]) {
  flex-shrink: 0;
  padding: 0.5rem;
  border-radius: var(--radius-md);
  font-weight: 500;
}
.markdown-body :deep([data-copy-code]:hover) {
  background: var(--muted);
  color: var(--foreground);
}
.markdown-body :deep(pre) {
  overflow-x: auto;
  padding: 0.875rem 1rem;
  line-height: 1.6;
  tab-size: 2;
}
.markdown-body :deep(pre code) {
  background: transparent;
  padding: 0;
}
.markdown-body :deep(blockquote) {
  border-left: 2px solid var(--border);
  padding-inline-start: 1em;
  color: var(--muted-foreground);
}
.markdown-body :deep(:is(h1, h2, h3, h4, h5, h6)) {
  font-weight: 600;
  line-height: 1.5;
  letter-spacing: -0.015em;
}
.markdown-body :deep(:is(h1, h2, h3, h4, h5, h6):not(:first-child)) {
  margin-top: 1.35em;
}
.markdown-body :deep(:is(h1, h2, h3, h4, h5, h6) + *) {
  margin-top: 0.45em;
}
.markdown-body :deep(h1) {
  font-size: 1.35em;
}
.markdown-body :deep(h2) {
  font-size: 1.15em;
}
.markdown-body :deep(hr) {
  border-color: var(--border);
}
.markdown-body :deep(.md-table) {
  overflow-x: auto;
}
.markdown-body :deep(table) {
  width: 100%;
  border-collapse: collapse;
  line-height: 1.5;
}
.markdown-body :deep(thead tr),
.markdown-body :deep(tbody tr:not(:last-child)) {
  border-bottom: 1px solid var(--border);
}
.markdown-body :deep(tbody tr:hover) {
  background: color-mix(in oklab, var(--muted) 50%, transparent);
}
.markdown-body :deep(th),
.markdown-body :deep(td) {
  padding: 0.625rem 0.75rem;
  text-align: left;
  vertical-align: middle;
  overflow-wrap: normal;
}
.markdown-body :deep(th) {
  font-weight: 500;
  color: var(--foreground);
  white-space: nowrap;
  background: color-mix(in oklab, var(--muted) 35%, transparent);
}
.markdown-body :deep(td) {
  min-width: min(6em, 24vw);
}
.markdown-body :deep(:is([data-copy-code], .md-table, pre):focus-visible) {
  outline: 2px solid var(--ring);
  outline-offset: -2px;
}
.markdown-body.is-streaming :deep(> p:last-child) {
  display: inline;
}
.markdown-body.is-streaming::after {
  content: '';
  display: inline-block;
  width: 0.375rem;
  height: 1rem;
  margin-left: 0.125rem;
  transform: translateY(0.15rem);
  border-radius: 0.125rem;
  background: color-mix(in oklab, var(--foreground) 60%, transparent);
}
@media (prefers-reduced-motion: no-preference) {
  .markdown-body.is-streaming::after {
    animation: markdown-caret 1s steps(1) infinite;
  }
}
@keyframes markdown-caret {
  50% {
    opacity: 0;
  }
}
</style>
