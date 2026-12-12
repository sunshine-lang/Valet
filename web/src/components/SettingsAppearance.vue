<script setup lang="ts">
import { CheckIcon, MonitorIcon, MoonIcon, SunIcon } from '@lucide/vue'
import { useTheme } from '@/composables/useTheme'

const { preference } = useTheme()
const options = [
  { value: 'auto', label: '跟随系统', icon: MonitorIcon, preview: ['light', 'dark'] },
  { value: 'light', label: '浅色', icon: SunIcon, preview: ['light'] },
  { value: 'dark', label: '深色', icon: MoonIcon, preview: ['dark'] },
] as const
</script>

<template>
  <div role="group" aria-labelledby="theme-heading">
    <h3 id="theme-heading" class="mt-4 mb-3 text-sm font-medium max-[610px]:mt-1.5">界面主题</h3>
    <div class="themes">
      <button
        v-for="{ value, label, icon, preview } in options"
        :key="value"
        type="button"
        :aria-pressed="preference === value"
        class="choice focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-ring"
        @click="preference = value"
      >
        <span class="preview" aria-hidden="true">
          <svg
            v-for="tone in preview" :key="tone" :class="{ night: tone === 'dark' }"
            viewBox="0 0 160 104" fill="var(--writing)"
          >
            <rect width="40" height="104" fill="var(--pane)" />
            <rect x="8" y="10" width="21" height="4" rx="2" fill="var(--title)" />
            <rect x="6" y="23" width="27" height="7" rx="3.5" fill="var(--highlight)" />
            <rect x="10" y="38" width="21" height="3" rx="1.5" />
            <rect x="10" y="47" width="17" height="3" rx="1.5" />
            <circle cx="13" cy="91" r="5" fill="var(--dot)" />
            <rect x="94" y="16" width="51" height="13" rx="6.5" fill="var(--pane)" />
            <rect x="54" y="41" width="86" height="4" rx="2" />
            <rect x="54" y="50" width="61" height="4" rx="2" />
            <rect x="53" y="74" width="94" height="20" rx="5" fill="var(--pane)" />
            <circle cx="138" cy="84" r="4.5" fill="var(--dot)" />
          </svg>
        </span>
        <span class="choice-label">
          <component :is="icon" aria-hidden="true" class="size-[1.15em]" />
          {{ label }}
          <CheckIcon v-if="preference === value" aria-hidden="true" class="size-[1.1em] stroke-[2.4] text-ring" />
        </span>
      </button>
    </div>
    <p role="status" class="mt-[18px] text-[12.5px] leading-relaxed text-muted-foreground max-[610px]:mt-2">
      {{ preference === 'auto' ? '外观会随系统的浅色或深色模式切换。' : '切换后立即生效。' }}
    </p>
  </div>
</template>

<style scoped>
.themes {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
  padding: 2px;
}

.choice {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding-bottom: 6px;
  border-radius: 10px;
  color: var(--sidebar-foreground);
  cursor: pointer;
}

.choice-label {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-height: 22px;
  font-size: 13px;
}

.preview {
  position: relative;
  width: 100%;
  aspect-ratio: 160 / 104;
  overflow: hidden;
  border-radius: 10px;
  box-shadow: 0 0 0 1px var(--input);
}

.choice:hover .preview { box-shadow: 0 0 0 1px var(--muted-foreground); }
.choice[aria-pressed="true"] { color: var(--foreground); font-weight: 500; }
.choice[aria-pressed="true"] .preview {
  box-shadow: 0 0 0 2px var(--background), 0 0 0 4px var(--workspace-action);
}

.preview svg {
  --pane: #f1f2f5;
  --title: #d5d9df;
  --writing: #dddfe5;
  --highlight: #dde7ff;
  --dot: #6087de;
  position: absolute;
  inset: 0;
  width: 100%;
  background: white;
}

.preview .night {
  --pane: #27282b;
  --title: #5c5e66;
  --writing: #3e4045;
  --highlight: #394769;
  --dot: #97b2ff;
  background: #191a1d;
}

.preview svg + svg { clip-path: polygon(67% 0, 100% 0, 100% 100%, 33% 100%); }

@media (prefers-reduced-motion: no-preference) {
  .preview { transition: box-shadow 150ms; }
}

@media (max-width: 760px) {
  .themes { gap: 12px; }
}

@media (max-width: 610px) {
  .themes { gap: 11px; }
  .choice-label { font-size: 12px; gap: 3px; }
}

@media (max-width: 370px) {
  .themes { grid-template-columns: minmax(0, 1fr); gap: 4px; }
  .choice { flex-direction: row; align-items: center; gap: 16px; min-height: 64px; padding: 0; }
  .preview { width: 78px; }
  .choice-label { font-size: 13px; gap: 7px; }
}
</style>
