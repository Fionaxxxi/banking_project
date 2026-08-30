<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { $fetch } from 'ofetch'
import { useCsrf } from '../../composables/useCsrf'
import ChatComark from './Comark'

interface ResearchTask {
  task_id: string
  question: string
  purpose?: string
  dependencies?: string[]
  source_scope?: string[]
  acceptance_criteria?: string[]
  max_searches?: number
  status?: string
  evidence_ids?: string[]
  attempts?: number
  critical?: boolean
}

interface ResearchPlan {
  objective: string
  tasks: ResearchTask[]
  source_scope: string[]
  max_total_searches: number
  max_parallel_tasks: number
  report_spec?: Record<string, unknown>
  version: number
}

const props = defineProps<{ data: Record<string, any> }>()
const { csrf, headerName } = useCsrf()
const toast = useToast()
const researchId = computed(() => String(props.data.researchId || props.data.research_id || ''))
const state = ref<Record<string, any>>({
  research_id: researchId.value,
  status: props.data.status,
  approval_stage: props.data.approvalStage,
  approval_request_id: props.data.approvalRequestId,
  plan: props.data.plan,
})
const draft = ref<ResearchPlan | null>(clonePlan(props.data.plan))
const busy = ref(false)
const comment = ref('')
const excludedEvidenceIds = ref<string[]>([])
const rerunTaskIds = ref<string[]>([])
const sectionFeedback = ref<Record<string, string>>({})
let pollTimer: ReturnType<typeof setTimeout> | null = null

function clonePlan(plan: any): ResearchPlan | null {
  return plan ? JSON.parse(JSON.stringify(plan)) : null
}

const awaitingApproval = computed(() => state.value.status === 'awaiting_approval')
const planApproval = computed(() => awaitingApproval.value && state.value.approval_stage === 'plan')
const scopeApproval = computed(() => awaitingApproval.value && state.value.approval_stage === 'scope_change')
const evidenceApproval = computed(() => awaitingApproval.value && state.value.approval_stage === 'evidence_review')
const finalReportApproval = computed(() => awaitingApproval.value && state.value.approval_stage === 'final_report')
const terminal = computed(() => ['completed', 'failed', 'cancelled'].includes(state.value.status))
const canApprove = computed(() => state.value.can_approve !== false)
const statusText = computed(() => (new Map<string, string>(Object.entries({
  awaiting_approval: ({ scope_change: '等待范围/预算审批', evidence_review: '等待证据审查', final_report: '等待报告批准' } as Record<string, string>)[state.value.approval_stage] || '等待计划审批', ready: '已批准，等待执行', researching: '正在研究',
  synthesizing: '正在生成报告', verifying: '正在校验报告', completed: '研究完成',
  failed: '研究失败', cancelled: '已拒绝或取消',
}))).get(String(state.value.status)) || String(state.value.status || '未知状态'))

async function refresh() {
  if (!researchId.value) return
  state.value = await $fetch(`/api/research/${encodeURIComponent(researchId.value)}/approval`)
  if (state.value.plan && (!draft.value || draft.value.version !== state.value.plan.version)) {
    draft.value = clonePlan(state.value.plan)
  }
  if (!terminal.value && !awaitingApproval.value) schedulePoll()
}

function schedulePoll() {
  if (pollTimer) clearTimeout(pollTimer)
  pollTimer = setTimeout(() => refresh().catch(() => undefined), 1000)
}

async function savePlan() {
  if (!draft.value) return
  busy.value = true
  try {
    const updated: any = await $fetch(`/api/research/${encodeURIComponent(researchId.value)}/plan`, {
      method: 'PATCH',
      headers: { [headerName]: csrf() },
      body: {
        expected_version: draft.value.version,
        objective: draft.value.objective,
        tasks: draft.value.tasks,
        source_scope: draft.value.source_scope,
        max_total_searches: draft.value.max_total_searches,
        max_parallel_tasks: draft.value.max_parallel_tasks,
        report_spec: draft.value.report_spec,
      },
    })
    state.value = { ...state.value, ...updated }
    draft.value = clonePlan(updated.plan)
    toast.add({ title: '研究计划已保存', color: 'success' })
  } catch (error: any) {
    toast.add({ title: '计划保存失败', description: error?.data?.message || error.message, color: 'error' })
    await refresh().catch(() => undefined)
  } finally {
    busy.value = false
  }
}

async function decide(decision: 'approve' | 'revise' | 'replan' | 'reject' | 'continue_with_gaps') {
  if (!draft.value) return
  busy.value = true
  try {
    const updated: any = await $fetch(`/api/research/${encodeURIComponent(researchId.value)}/approval/decisions`, {
      method: 'POST',
      headers: { [headerName]: csrf() },
      body: {
        decision,
        expected_version: draft.value.version,
        comment: comment.value,
        ...(decision === 'replan' ? { replan_query: draft.value.objective } : {}),
        excluded_evidence_ids: excludedEvidenceIds.value,
        rerun_task_ids: rerunTaskIds.value,
        section_feedback: sectionFeedback.value,
        idempotency_key: `${state.value.approval_request_id || researchId.value}:${decision}:${draft.value.version}`,
      },
    })
    state.value = { ...state.value, ...updated }
    draft.value = clonePlan(updated.plan)
    comment.value = ''
    excludedEvidenceIds.value = []
    rerunTaskIds.value = []
    toast.add({ title: decision === 'approve' ? '计划已批准，开始研究' : decision === 'reject' ? '研究已拒绝' : '计划已重新生成', color: decision === 'reject' ? 'neutral' : 'success' })
    if (!terminal.value && !awaitingApproval.value) schedulePoll()
  } catch (error: any) {
    toast.add({ title: '审批操作失败', description: error?.data?.message || error.message, color: 'error' })
    await refresh().catch(() => undefined)
  } finally {
    busy.value = false
  }
}

onMounted(() => refresh().catch(() => undefined))
onBeforeUnmount(() => { if (pollTimer) clearTimeout(pollTimer) })
</script>

<template>
  <UCard class="my-3 border border-emerald-500/30 bg-emerald-950/10">
    <template #header>
      <div class="flex items-center justify-between gap-3">
        <div>
          <p class="font-semibold text-emerald-300">
            {{ evidenceApproval ? 'Deep Research 证据审查' : finalReportApproval ? 'Deep Research 报告审批' : scopeApproval ? 'Deep Research 范围与预算审批' : 'Deep Research 计划审批' }}
          </p>
          <p class="text-xs text-zinc-400">
            {{ researchId }}
          </p>
        </div>
        <UBadge :color="state.status === 'failed' ? 'error' : state.status === 'completed' ? 'success' : 'neutral'">
          {{ statusText }}
        </UBadge>
      </div>
    </template>

    <div
      v-if="draft"
      class="space-y-4"
    >
      <div v-if="!evidenceApproval && !finalReportApproval">
        <label class="mb-1 block text-xs text-zinc-400">研究目标</label>
        <UTextarea
          v-model="draft.objective"
          :disabled="!planApproval || busy"
          autoresize
        />
      </div>

      <div v-if="!evidenceApproval">
        <div class="mb-2 flex items-center justify-between">
          <span class="text-sm font-medium">研究子任务</span>
          <span class="text-xs text-zinc-400">计划版本 v{{ draft.version }}</span>
        </div>
        <div
          v-for="(task, index) in draft.tasks"
          :key="task.task_id"
          class="mb-2 rounded-lg border border-zinc-700 p-3"
        >
          <p class="mb-1 text-xs text-zinc-500">
            {{ task.task_id }} · 最大检索 {{ task.max_searches ?? 3 }} 次
          </p>
          <UTextarea
            v-model="task.question"
            :disabled="!planApproval || busy"
            autoresize
          />
          <UButton
            v-if="planApproval && draft.tasks.length > 1"
            class="mt-2"
            size="xs"
            color="neutral"
            variant="ghost"
            @click="draft.tasks.splice(index, 1)"
          >
            删除子任务
          </UButton>
        </div>
        <UButton
          v-if="planApproval"
          size="xs"
          color="neutral"
          variant="soft"
          @click="draft.tasks.push({ task_id: `task-${draft.tasks.length + 1}`, question: '新增研究问题', max_searches: 3, dependencies: [], source_scope: [], acceptance_criteria: ['至少一个可追溯证据'], status: 'pending', evidence_ids: [], attempts: 0, critical: true })"
        >
          新增子任务
        </UButton>
      </div>

      <div v-if="planApproval || scopeApproval" class="grid gap-3 sm:grid-cols-3">
        <UFormField label="总搜索预算">
          <UInput
            v-model.number="draft.max_total_searches"
            type="number"
            :min="1"
            :max="100"
            :disabled="!planApproval || busy"
          />
        </UFormField>
        <UFormField label="并行任务数">
          <UInput
            v-model.number="draft.max_parallel_tasks"
            type="number"
            :min="1"
            :max="10"
            :disabled="!planApproval || busy"
          />
        </UFormField>
        <UFormField label="知识来源">
          <UInput
            :model-value="draft.source_scope.join(',')"
            :disabled="!planApproval || busy"
            @update:model-value="draft.source_scope = String($event).split(',').map(v => v.trim()).filter(Boolean)"
          />
        </UFormField>
      </div>

      <UTextarea
        v-if="awaitingApproval"
        v-model="comment"
        placeholder="可选：填写审批意见或重新规划要求"
        :disabled="busy"
        autoresize
      />

      <div v-if="awaitingApproval && !canApprove" class="rounded-lg border border-amber-500/30 bg-amber-950/10 p-3 text-sm text-amber-200">
        当前审批需要指定审批人处理。原因：{{ state.authorization_reason || '你没有此阶段的审批权限' }}。你仍可查看任务状态，但不能提交审批决定。
      </div>
      <p v-if="awaitingApproval && state.approval_expires_at" class="text-xs text-zinc-500">
        审批截止：{{ new Date(state.approval_expires_at).toLocaleString() }} · 超时策略：{{ state.approval_timeout_action === 'cancel' ? '自动取消' : '继续等待，绝不自动批准' }}
      </p>

      <div
        v-if="planApproval"
        class="flex flex-wrap gap-2"
      >
        <UButton
          :loading="busy" :disabled="!canApprove"
          color="neutral"
          variant="soft"
          @click="savePlan"
        >
          保存修改
        </UButton>
        <UButton
          :loading="busy" :disabled="!canApprove"
          color="success"
          @click="decide('approve')"
        >
          批准并开始研究
        </UButton>
        <UButton
          :loading="busy" :disabled="!canApprove"
          color="warning"
          variant="soft"
          @click="decide('replan')"
        >
          要求重新规划
        </UButton>
        <UButton
          :loading="busy" :disabled="!canApprove"
          color="error"
          variant="ghost"
          @click="decide('reject')"
        >
          拒绝任务
        </UButton>
      </div>

      <div
        v-else-if="scopeApproval"
        class="space-y-3 rounded-lg border border-amber-500/30 bg-amber-950/10 p-4"
      >
        <p class="text-sm font-medium text-amber-300">
          Agent 需要扩大已批准的范围后才能继续
        </p>
        <p class="text-sm text-zinc-300">
          原因：{{ state.pending_change?.reason || '范围发生变化' }}；已使用 {{ state.budget_usage?.consumed_searches || 0 }} 次检索，预算将从 {{ state.pending_change?.current_budget || 0 }} 调整为 {{ state.pending_change?.requested_budget || 0 }}。
        </p>
        <p
          v-if="state.pending_change?.requested_sources?.length"
          class="text-sm text-zinc-300"
        >
          新增来源：{{ state.pending_change.requested_sources.join(', ') }}
        </p>
        <div class="flex flex-wrap gap-2">
          <UButton
            :loading="busy" :disabled="!canApprove"
            color="success"
            @click="decide('approve')"
          >
            批准扩展并继续
          </UButton>
          <UButton
            :loading="busy" :disabled="!canApprove"
            color="warning"
            variant="soft"
            @click="decide('continue_with_gaps')"
          >
            不扩展，按现有证据生成
          </UButton>
          <UButton
            :loading="busy" :disabled="!canApprove"
            color="error"
            variant="ghost"
            @click="decide('reject')"
          >
            终止研究
          </UButton>
        </div>
      </div>

      <div
        v-else-if="evidenceApproval"
        class="space-y-4"
      >
        <div class="grid gap-3 sm:grid-cols-3">
          <div class="rounded-lg border border-zinc-700 p-3"><p class="text-xs text-zinc-400">有效证据</p><p class="text-xl font-semibold">{{ state.evidence_review?.included_count || 0 }}</p></div>
          <div class="rounded-lg border border-zinc-700 p-3"><p class="text-xs text-zinc-400">已覆盖子任务</p><p class="text-xl font-semibold">{{ state.evidence_review?.covered_task_ids?.length || 0 }}/{{ draft.tasks.length }}</p></div>
          <div class="rounded-lg border border-zinc-700 p-3"><p class="text-xs text-zinc-400">证据冲突</p><p class="text-xl font-semibold">{{ state.evidence_review?.conflicts?.length || 0 }}</p></div>
        </div>
        <div v-if="state.evidence_review?.missing_task_ids?.length" class="rounded-lg border border-amber-500/30 bg-amber-950/10 p-3 text-sm text-amber-200">
          缺少证据的关键子任务：{{ state.evidence_review.missing_task_ids.join(', ') }}
        </div>
        <div v-if="state.evidence_review?.conflicts?.length" class="rounded-lg border border-red-500/30 bg-red-950/10 p-3 text-sm text-red-200">
          <p v-for="conflict in state.evidence_review.conflicts" :key="conflict.claim_key">{{ conflict.claim_key }} 存在不同取值：{{ conflict.values.join(' / ') }}</p>
        </div>
        <div class="space-y-2">
          <label v-for="item in state.evidence" :key="item.evidence_id" class="flex gap-3 rounded-lg border border-zinc-700 p-3">
            <input v-model="excludedEvidenceIds" type="checkbox" :value="item.evidence_id" class="mt-1">
            <span><span class="block text-sm font-medium">{{ item.title || item.canonical_uri }}</span><span class="block text-xs text-zinc-400">{{ item.excerpt?.slice(0, 240) }}</span><span class="mt-1 block text-xs text-zinc-500">来源：{{ item.source_type }} · {{ item.canonical_uri }}</span></span>
          </label>
        </div>
        <div>
          <p class="mb-2 text-sm font-medium">需要补充检索的子任务</p>
          <label v-for="task in draft.tasks" :key="task.task_id" class="mr-4 inline-flex items-center gap-2 text-sm"><input v-model="rerunTaskIds" type="checkbox" :value="task.task_id">{{ task.question }}</label>
        </div>
        <div class="flex flex-wrap gap-2">
          <UButton :loading="busy" :disabled="!canApprove" color="success" @click="decide('approve')">接受证据并生成草稿</UButton>
          <UButton :disabled="!canApprove || !rerunTaskIds.length" :loading="busy" color="warning" variant="soft" @click="decide('revise')">补充所选子任务</UButton>
          <UButton :loading="busy" :disabled="!canApprove" color="neutral" variant="soft" @click="decide('continue_with_gaps')">接受缺口并继续</UButton>
          <UButton :loading="busy" :disabled="!canApprove" color="error" variant="ghost" @click="decide('reject')">终止研究</UButton>
        </div>
      </div>

      <div
        v-else-if="finalReportApproval"
        class="space-y-4"
      >
        <div class="rounded-lg border border-zinc-700 p-4">
          <p class="mb-3 text-xs text-zinc-400">报告草稿 v{{ state.report_version }}（批准前不可导出）</p>
          <ChatComark :markdown="state.draft_report || ''" :streaming="false" />
        </div>
        <div class="space-y-2">
          <p class="text-sm font-medium">按章节填写修改意见（可选）</p>
          <UInput v-for="task in draft.tasks" :key="task.task_id" v-model="sectionFeedback[task.task_id]" :placeholder="`${task.question}：修改意见`" />
        </div>
        <div>
          <p class="mb-2 text-sm font-medium">需要重新检索并生成的章节（可选）</p>
          <label v-for="task in draft.tasks" :key="task.task_id" class="mr-4 inline-flex items-center gap-2 text-sm"><input v-model="rerunTaskIds" type="checkbox" :value="task.task_id">{{ task.question }}</label>
        </div>
        <div class="flex flex-wrap gap-2">
          <UButton :loading="busy" :disabled="!canApprove" color="success" @click="decide('approve')">批准最终报告</UButton>
          <UButton :loading="busy" :disabled="!canApprove" color="warning" variant="soft" @click="decide('revise')">{{ rerunTaskIds.length ? '重跑所选章节' : '按意见修改草稿' }}</UButton>
          <UButton :loading="busy" :disabled="!canApprove" color="error" variant="ghost" @click="decide('reject')">拒绝报告</UButton>
        </div>
      </div>

      <div
        v-else-if="state.status === 'completed' && state.report"
        class="border-t border-zinc-700 pt-4"
      >
        <ChatComark
          :markdown="state.report"
          :streaming="false"
        />
      </div>
      <p
        v-else-if="state.status === 'failed'"
        class="text-sm text-red-400"
      >
        {{ state.error || '研究执行失败' }}
      </p>
      <p
        v-else-if="!terminal"
        class="text-sm text-zinc-400"
      >
        审批已通过，研究将在后台执行；页面刷新后仍可恢复当前状态。
      </p>
      <div v-if="state.approval_history?.length" class="border-t border-zinc-700 pt-4">
        <p class="mb-2 text-sm font-medium">审批时间线</p>
        <div v-for="record in state.approval_history" :key="record.approval_id" class="mb-2 text-xs text-zinc-400">
          {{ new Date(record.decided_at).toLocaleString() }} · {{ record.stage }} · {{ record.actor_user_id }} · {{ record.decision }}<span v-if="record.comment"> · {{ record.comment }}</span>
        </div>
      </div>
    </div>
  </UCard>
</template>
