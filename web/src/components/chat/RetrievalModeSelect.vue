<script setup lang="ts">
import { computed } from 'vue'

type RetrievalMode = 'hybrid' | 'vector' | 'bm25'

const props = defineProps<{ modelValue: RetrievalMode }>()
const emit = defineEmits<{
  (event: 'update:modelValue', value: RetrievalMode): void
}>()

const modes: Array<{ value: RetrievalMode, label: string, description: string }> = [
  { value: 'hybrid', label: '混合检索', description: '融合语义与关键词，适合大多数问题' },
  { value: 'vector', label: '向量检索', description: '侧重语义相似，适合概念与长句表达' },
  { value: 'bm25', label: '关键词检索', description: '侧重术语和精确字段匹配' },
]

const selected = computed(() => modes.find(mode => mode.value === props.modelValue) ?? {
  value: 'hybrid' as const,
  label: '混合检索',
  description: '融合语义与关键词，适合大多数问题',
})
</script>

<template>
  <UDropdownMenu
    :items="[modes.map(mode => ({
      label: mode.label,
      description: mode.description,
      icon: modelValue === mode.value ? 'i-lucide-check' : 'i-lucide-search',
      onSelect: () => emit('update:modelValue', mode.value)
    }))]"
    :content="{ align: 'start', side: 'top' }"
  >
    <UButton
      color="neutral"
      variant="ghost"
      size="sm"
      icon="i-lucide-sliders-horizontal"
      trailing-icon="i-lucide-chevron-down"
      class="composer-tool"
      :aria-label="`检索模式：${selected.label}`"
    >
      {{ selected.label }}
    </UButton>
  </UDropdownMenu>
</template>
