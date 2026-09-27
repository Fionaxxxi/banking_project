<script setup lang="ts">
import ChatComark from '../Comark'

defineProps<{ state: Record<string, any>, tasks: any[], busy: boolean, canApprove: boolean }>()
const sectionFeedback = defineModel<Record<string, string>>('sectionFeedback', { required: true })
const rerunTaskIds = defineModel<string[]>('rerunTaskIds', { required: true })
const emit = defineEmits<{ decide: [decision: 'approve' | 'revise' | 'reject'] }>()

</script>

<template>
  <div class="space-y-4">
    <div class="rounded-xl border border-default bg-elevated/20 p-4"><p class="mb-3 text-xs text-muted">报告草稿 v{{ state.report_version }}（批准前不可导出）</p><ChatComark :markdown="state.draft_report || ''" :streaming="false" /></div>
    <div class="space-y-2"><p class="text-sm font-medium text-highlighted">按章节填写修改意见（可选）</p><UInput v-for="task in tasks" :key="task.task_id" v-model="sectionFeedback[task.task_id]" :placeholder="`${task.question}：修改意见`" /></div>
    <div><p class="mb-2 text-sm font-medium text-highlighted">需要重新检索并生成的章节（可选）</p><label v-for="task in tasks" :key="task.task_id" class="mr-4 inline-flex items-center gap-2 text-sm"><input v-model="rerunTaskIds" type="checkbox" :value="task.task_id">{{ task.question }}</label></div>
    <div class="sticky bottom-3 z-10 flex flex-wrap gap-2 rounded-xl border border-default bg-default/95 p-3 shadow-sm backdrop-blur">
      <UButton :loading="busy" :disabled="!canApprove" color="primary" @click="emit('decide', 'approve')">批准最终报告</UButton>
      <UButton :loading="busy" :disabled="!canApprove" color="neutral" variant="outline" @click="emit('decide', 'revise')">{{ rerunTaskIds.length ? '重跑所选章节' : '按意见修改草稿' }}</UButton>
      <UButton :loading="busy" :disabled="!canApprove" color="error" variant="ghost" @click="emit('decide', 'reject')">拒绝报告</UButton>
    </div>
    <p class="text-xs text-muted">报告批准后可下载 PDF、Word 和 Markdown 格式。</p>
  </div>
</template>
