<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{
  status?: string
  approvalStage?: string | null
  executionPhase?: string | null
}>()

const steps = [
  { key: 'plan', label: '计划' },
  { key: 'execution', label: '执行' },
  { key: 'evidence', label: '证据' },
  { key: 'report', label: '报告' },
]

const activeIndex = computed(() => {
  if (props.status === 'completed' || props.approvalStage === 'final_report' || props.executionPhase === 'final_approval') return 3
  if (props.approvalStage === 'evidence_review' || props.executionPhase === 'synthesis') return 2
  if (['ready', 'researching', 'synthesizing', 'verifying'].includes(props.status || '') || props.approvalStage === 'scope_change') return 1
  return 0
})
</script>

<template>
  <ol class="grid grid-cols-4 gap-2" aria-label="研究阶段">
    <li v-for="(step, index) in steps" :key="step.key" class="min-w-0">
      <div class="mb-2 h-0.5 rounded-full" :class="index <= activeIndex ? 'bg-primary-500' : 'bg-default'" />
      <div class="flex items-center gap-2 text-xs" :class="index === activeIndex ? 'font-medium text-highlighted' : index < activeIndex ? 'text-muted' : 'text-dimmed'">
        <span class="flex size-5 shrink-0 items-center justify-center rounded-full border text-[10px]" :class="index <= activeIndex ? 'border-primary-500/60 bg-primary-500/10 text-primary' : 'border-default'">
          <UIcon v-if="index < activeIndex" name="i-lucide-check" class="size-3" />
          <span v-else>{{ index + 1 }}</span>
        </span>
        <span class="truncate">{{ step.label }}</span>
      </div>
    </li>
  </ol>
</template>
