<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { $fetch } from 'ofetch'
import { useCsrf } from '../../composables/useCsrf'
import ChatComark from './Comark'
import ResearchStageStepper from './research/ResearchStageStepper.vue'
import ResearchPlanPanel from './research/ResearchPlanPanel.vue'
import ResearchEvidencePanel from './research/ResearchEvidencePanel.vue'
import ResearchReportPanel from './research/ResearchReportPanel.vue'
import ResearchTimeline from './research/ResearchTimeline.vue'

interface ResearchTask {
  task_id: string
  question: string
  purpose?: string
  dependencies?: string[]
  source_scope?: string[]
  acceptance_criteria?: string[]
  planned_tools?: string[]
  expected_output?: string
  verification_steps?: string[]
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
const revisionDialogOpen = ref(false)
const abandonDialogOpen = ref(false)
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
  window.dispatchEvent(new CustomEvent('agent-trace-update', { detail: { mode: 'deep_research', ...state.value } }))
  if (state.value.plan && (!draft.value || draft.value.version !== state.value.plan.version)) {
    draft.value = clonePlan(state.value.plan)
  }
  if (!terminal.value && !awaitingApproval.value) schedulePoll()
}

function schedulePoll() {
  if (pollTimer) clearTimeout(pollTimer)
  pollTimer = setTimeout(() => refresh().catch(() => undefined), 1000)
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

async function submitRevision() {
  if (!comment.value.trim()) {
    toast.add({ title: '请填写需要修改的内容', color: 'warning' })
    return
  }
  revisionDialogOpen.value = false
  await decide('replan')
}

async function abandonResearch() {
  abandonDialogOpen.value = false
  if (!comment.value.trim()) comment.value = '用户主动放弃此次研究'
  await decide('reject')
}

function exportUrl(format: 'markdown' | 'docx' | 'pdf') {
  return `/api/research/${encodeURIComponent(researchId.value)}/export?format=${format}`
}

onMounted(() => refresh().catch(() => undefined))
onBeforeUnmount(() => { if (pollTimer) clearTimeout(pollTimer) })
</script>

<template>
  <UCard class="my-4 overflow-hidden border border-default bg-default shadow-sm">
    <template #header>
      <div class="flex items-center justify-between gap-3">
        <div class="flex min-w-0 items-center gap-3">
          <div class="flex size-9 shrink-0 items-center justify-center rounded-lg border border-primary-500/20 bg-primary-500/8 text-primary">
            <UIcon name="i-lucide-telescope" class="size-4" />
          </div>
          <div class="min-w-0">
          <p class="font-semibold text-highlighted">
            {{ evidenceApproval ? 'Deep Research 证据审查' : finalReportApproval ? 'Deep Research 报告审批' : scopeApproval ? 'Deep Research 范围与预算审批' : 'Deep Research 计划审批' }}
          </p>
          <p class="truncate text-xs text-muted">
            {{ researchId }}
          </p>
          </div>
        </div>
        <UBadge :color="state.status === 'failed' ? 'error' : 'neutral'" variant="soft">
          {{ statusText }}
        </UBadge>
      </div>
    </template>

    <div
      v-if="draft"
      class="space-y-6"
    >
      <ResearchStageStepper
        :status="state.status"
        :approval-stage="state.approval_stage"
        :execution-phase="state.execution_phase"
      />
      <section class="min-w-0 space-y-5">
      <ResearchPlanPanel
        v-if="planApproval || (!evidenceApproval && !finalReportApproval && !scopeApproval)"
        v-model="draft"
        :editable="false"
        :busy="busy"
        :state="state"
        :status-text="statusText"
      />

      <div v-if="awaitingApproval && !canApprove" class="rounded-xl border border-default bg-elevated/50 p-3 text-sm text-muted">
        <UIcon name="i-lucide-lock-keyhole" class="mr-1 inline size-4" />
        当前审批需要指定审批人处理。原因：{{ state.authorization_reason || '你没有此阶段的审批权限' }}。你仍可查看任务状态，但不能提交审批决定。
      </div>
      <p v-if="awaitingApproval && state.approval_expires_at" class="text-xs text-dimmed">
        审批截止：{{ new Date(state.approval_expires_at).toLocaleString() }} · 超时策略：{{ state.approval_timeout_action === 'cancel' ? '自动取消' : '继续等待，绝不自动批准' }}
      </p>

      <div
        v-if="scopeApproval"
        class="space-y-3 rounded-xl border border-default bg-elevated/35 p-4"
      >
        <p class="text-sm font-medium text-highlighted">
          <UIcon name="i-lucide-expand" class="mr-1 inline size-4 text-primary" />
          Agent 需要扩大已批准的范围后才能继续
        </p>
        <p class="text-sm text-muted">
          原因：{{ state.pending_change?.reason || '范围发生变化' }}；已使用 {{ state.budget_usage?.consumed_searches || 0 }} 次检索，预算将从 {{ state.pending_change?.current_budget || 0 }} 调整为 {{ state.pending_change?.requested_budget || 0 }}。
        </p>
        <p
          v-if="state.pending_change?.requested_sources?.length"
          class="text-sm text-muted"
        >
          新增来源：{{ state.pending_change.requested_sources.join(', ') }}
        </p>
        <div class="flex flex-wrap gap-2">
          <UButton
            :loading="busy" :disabled="!canApprove"
            color="primary"
            @click="decide('approve')"
          >
            批准扩展并继续
          </UButton>
          <UButton
            :loading="busy" :disabled="!canApprove"
            color="neutral"
            variant="outline"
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

      <ResearchEvidencePanel
        v-if="evidenceApproval"
        v-model:excluded-evidence-ids="excludedEvidenceIds"
        v-model:rerun-task-ids="rerunTaskIds"
        :state="state"
        :tasks="draft.tasks"
        :busy="busy"
        :can-approve="canApprove"
        @decide="decide"
      />

      <ResearchReportPanel
        v-if="finalReportApproval"
        v-model:section-feedback="sectionFeedback"
        v-model:rerun-task-ids="rerunTaskIds"
        :state="state"
        :tasks="draft.tasks"
        :busy="busy"
        :can-approve="canApprove"
        @decide="decide"
      />

      <div
        v-else-if="state.status === 'completed' && state.report"
        class="space-y-4 border-t border-default pt-4"
      >
        <div class="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-primary-500/20 bg-primary-500/6 p-4">
          <div><p class="text-sm font-semibold text-highlighted">正式研究报告</p><p class="mt-1 text-xs text-muted">研究已经完成并通过审批，可下载为常用交付格式。</p></div>
          <div class="flex flex-wrap gap-2">
            <UButton :to="exportUrl('pdf')" external target="_blank" color="primary" icon="i-lucide-file-down">下载 PDF</UButton>
            <UButton :to="exportUrl('docx')" external target="_blank" color="neutral" variant="outline" icon="i-lucide-file-text">下载 Word</UButton>
            <UButton :to="exportUrl('markdown')" external target="_blank" color="neutral" variant="ghost" icon="i-lucide-download">下载 Markdown</UButton>
          </div>
        </div>
        <ChatComark
          :markdown="state.report"
          :streaming="false"
        />
      </div>
      <p
        v-else-if="state.status === 'failed'"
        class="text-sm text-error"
      >
        {{ state.error || '研究执行失败' }}
      </p>
      <p
        v-else-if="!terminal"
        class="text-sm text-muted"
      >
        审批已通过，研究将在后台执行；页面刷新后仍可恢复当前状态。
      </p>
      <ResearchTimeline :records="state.approval_history" />

      <div v-if="planApproval" class="space-y-3 border-t border-default pt-5">
        <div>
          <h3 class="text-sm font-semibold text-highlighted">审批</h3>
          <p class="mt-1 text-xs text-muted">确认目标、任务链、来源和证据检查满足要求后再开始执行。</p>
        </div>
        <div class="flex flex-wrap gap-2">
          <UButton :loading="busy" :disabled="!canApprove" color="primary" icon="i-lucide-check" @click="decide('approve')">同意计划并开始</UButton>
          <UButton :disabled="busy || !canApprove" color="neutral" variant="outline" icon="i-lucide-message-square-text" @click="revisionDialogOpen = true">提出修改</UButton>
          <UButton :disabled="busy || !canApprove" color="error" variant="ghost" icon="i-lucide-x" @click="abandonDialogOpen = true">放弃此次研究</UButton>
        </div>
      </div>
      </section>
    </div>
  </UCard>

  <UModal v-model:open="revisionDialogOpen" title="提出研究计划修改" description="告诉 Agent 哪些目标、来源、任务或交付形式需要调整。">
    <template #content>
      <div class="space-y-4 p-5">
        <div><h3 class="text-base font-semibold text-highlighted">提出研究计划修改</h3><p class="mt-1 text-sm text-muted">Agent 会保留研究目标语境，并根据你的意见重新生成计划。</p></div>
        <UTextarea v-model="comment" placeholder="例如：增加附件检索；按机构类型制作对比表；重点核验 2024—2025 年数据口径……" :disabled="busy" :rows="5" autofocus />
        <div class="flex justify-end gap-2"><UButton color="neutral" variant="ghost" @click="revisionDialogOpen = false">取消</UButton><UButton :loading="busy" color="primary" @click="submitRevision">提交修改意见</UButton></div>
      </div>
    </template>
  </UModal>

  <UModal v-model:open="abandonDialogOpen" title="放弃此次研究" description="当前计划将被取消，已生成的草案不会继续执行。">
    <template #content>
      <div class="space-y-4 p-5">
        <div><h3 class="text-base font-semibold text-highlighted">确认放弃此次研究？</h3><p class="mt-1 text-sm text-muted">此操作会终止当前研究任务，不影响其他对话和研究。</p></div>
        <div class="flex justify-end gap-2"><UButton color="neutral" variant="ghost" @click="abandonDialogOpen = false">返回</UButton><UButton :loading="busy" color="error" @click="abandonResearch">确认放弃</UButton></div>
      </div>
    </template>
  </UModal>
</template>
