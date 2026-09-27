<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import type { DropdownMenuItem } from '@nuxt/ui'

type FontScale = 'compact' | 'default' | 'large'

const storageKey = 'bank-agent-font-scale'
const selected = ref<FontScale>('default')
const options: Array<{ value: FontScale, label: string, description: string, size: string }> = [
  { value: 'compact', label: '紧凑', description: '适合信息密集阅读', size: '15px' },
  { value: 'default', label: '标准', description: '推荐的默认字号', size: '16px' },
  { value: 'large', label: '大字', description: '提高长文阅读舒适度', size: '18px' },
]

function applyFontScale(value: FontScale) {
  selected.value = value
  const option = options.find(item => item.value === value) || options[1]!
  document.documentElement.style.fontSize = option.size
  localStorage.setItem(storageKey, value)
}

onMounted(() => {
  const saved = localStorage.getItem(storageKey) as FontScale | null
  applyFontScale(options.some(item => item.value === saved) ? saved! : 'default')
})

const items = computed<DropdownMenuItem[][]>(() => [
  [{
    type: 'label',
    label: '字体大小',
  }],
  options.map(option => ({
    label: option.label,
    description: option.description,
    icon: option.value === 'compact'
      ? 'i-lucide-a-arrow-down'
      : option.value === 'large' ? 'i-lucide-a-arrow-up' : 'i-lucide-type',
    type: 'checkbox' as const,
    checked: selected.value === option.value,
    onSelect(event: Event) {
      event.preventDefault()
      applyFontScale(option.value)
    },
  })),
])
</script>

<template>
  <UDropdownMenu
    :items="items"
    :content="{ align: 'end', collisionPadding: 12 }"
    :ui="{ content: 'w-64' }"
  >
    <UButton
      color="neutral"
      variant="ghost"
      icon="i-lucide-settings-2"
      class="interaction-button"
      aria-label="显示设置"
    />
  </UDropdownMenu>
</template>
