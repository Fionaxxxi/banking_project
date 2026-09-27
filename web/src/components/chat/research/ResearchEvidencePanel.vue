<script setup lang="ts">
defineProps<{ state: Record<string, any>, tasks: any[], busy: boolean, canApprove: boolean }>()
const excludedEvidenceIds = defineModel<string[]>('excludedEvidenceIds', { required: true })
const rerunTaskIds = defineModel<string[]>('rerunTaskIds', { required: true })
const emit = defineEmits<{ decide: [decision: 'approve' | 'revise' | 'continue_with_gaps' | 'reject'] }>()
</script>

<template>
  <div class="space-y-4">
    <div class="grid gap-3 sm:grid-cols-3">
      <div class="rounded-xl border border-default bg-elevated/25 p-3"><p class="text-xs text-muted">有效证据</p><p class="mt-1 text-xl font-semibold text-highlighted">{{ state.evidence_review?.included_count || 0 }}</p></div>
      <div class="rounded-xl border border-default bg-elevated/25 p-3"><p class="text-xs text-muted">已覆盖子任务</p><p class="mt-1 text-xl font-semibold text-highlighted">{{ state.evidence_review?.covered_task_ids?.length || 0 }}/{{ tasks.length }}</p></div>
      <div class="rounded-xl border border-default bg-elevated/25 p-3"><p class="text-xs text-muted">证据冲突</p><p class="mt-1 text-xl font-semibold text-highlighted">{{ state.evidence_review?.conflicts?.length || 0 }}</p></div>
    </div>
    <div v-if="state.evidence_review?.missing_task_ids?.length" class="rounded-xl border border-default bg-elevated/50 p-3 text-sm text-muted"><UIcon name="i-lucide-circle-alert" class="mr-1 inline size-4" />缺少证据的关键子任务：{{ state.evidence_review.missing_task_ids.join(', ') }}</div>
    <div v-if="state.evidence_review?.conflicts?.length" class="rounded-xl border border-error/30 bg-error/5 p-3 text-sm text-error"><p v-for="conflict in state.evidence_review.conflicts" :key="conflict.claim_key">{{ conflict.claim_key }} 存在不同取值：{{ conflict.values.join(' / ') }}</p></div>
    <div class="space-y-2">
      <label v-for="item in state.evidence" :key="item.evidence_id" class="flex gap-3 rounded-xl border border-default bg-elevated/20 p-3 transition hover:border-primary-500/30">
        <input v-model="excludedEvidenceIds" type="checkbox" :value="item.evidence_id" class="mt-1">
        <span class="min-w-0"><span class="block text-sm font-medium text-highlighted">{{ item.title || item.canonical_uri }}</span><span class="mt-1 block text-xs text-muted">{{ item.excerpt?.slice(0, 240) }}</span><span class="mt-1 block truncate text-xs text-dimmed">来源：{{ item.source_type }} · {{ item.canonical_uri }}</span></span>
      </label>
    </div>
    <div><p class="mb-2 text-sm font-medium text-highlighted">需要补充检索的子任务</p><label v-for="task in tasks" :key="task.task_id" class="mr-4 inline-flex items-center gap-2 text-sm"><input v-model="rerunTaskIds" type="checkbox" :value="task.task_id">{{ task.question }}</label></div>
    <div class="sticky bottom-3 z-10 flex flex-wrap gap-2 rounded-xl border border-default bg-default/95 p-3 shadow-sm backdrop-blur">
      <UButton :loading="busy" :disabled="!canApprove" color="primary" @click="emit('decide', 'approve')">接受证据并生成草稿</UButton>
      <UButton :disabled="!canApprove || !rerunTaskIds.length" :loading="busy" color="neutral" variant="outline" @click="emit('decide', 'revise')">补充所选子任务</UButton>
      <UButton :loading="busy" :disabled="!canApprove" color="neutral" variant="soft" @click="emit('decide', 'continue_with_gaps')">接受缺口并继续</UButton>
      <UButton :loading="busy" :disabled="!canApprove" color="error" variant="ghost" @click="emit('decide', 'reject')">终止研究</UButton>
    </div>
  </div>
</template>
