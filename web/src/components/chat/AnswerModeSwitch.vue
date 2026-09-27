<script setup lang="ts">
defineProps<{ modelValue: 'chat' | 'deep_research' }>()

const emit = defineEmits<{
  (event: 'update:modelValue', value: 'chat' | 'deep_research'): void
}>()
</script>

<template>
  <div class="mode-switch" role="group" aria-label="回答模式">
    <button
      type="button"
      class="mode-switch__item"
      :class="{ 'is-active': modelValue === 'chat' }"
      :aria-pressed="modelValue === 'chat'"
      @click="emit('update:modelValue', 'chat')"
    >
      <UIcon name="i-lucide-message-square" class="size-3.5" />
      普通问答
    </button>
    <button
      type="button"
      class="mode-switch__item"
      :class="{ 'is-active': modelValue === 'deep_research' }"
      :aria-pressed="modelValue === 'deep_research'"
      @click="emit('update:modelValue', 'deep_research')"
    >
      <UIcon name="i-lucide-telescope" class="size-3.5" />
      Deep Research
    </button>
  </div>
</template>
