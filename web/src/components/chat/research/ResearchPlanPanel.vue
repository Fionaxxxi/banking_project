<script setup lang="ts">
import ResearchSummaryAside from './ResearchSummaryAside.vue'

interface ResearchTask {
  task_id: string
  question: string
  purpose?: string
  max_searches?: number
  dependencies?: string[]
  source_scope?: string[]
  acceptance_criteria?: string[]
  planned_tools?: string[]
  expected_output?: string
  verification_steps?: string[]
  tool_trace?: Array<{ step: number, tool: string, success: boolean, elapsed_ms?: number, evidence_count?: number }>
  status?: string
  critical?: boolean
}

interface ResearchPlan {
  objective: string
  tasks: ResearchTask[]
  source_scope: string[]
  max_total_searches: number
  max_parallel_tasks: number
  version: number
}

defineProps<{
  editable: boolean
  busy: boolean
  state: Record<string, any>
  statusText: string
}>()
const plan = defineModel<ResearchPlan>({ required: true })

function splitList(value: unknown) {
  return String(value || '').split(/[,，]/).map(item => item.trim()).filter(Boolean)
}

function addTask() {
  const previous = plan.value.tasks[plan.value.tasks.length - 1]?.task_id
  plan.value.tasks.push({
    task_id: `task-${plan.value.tasks.length + 1}`,
    question: '描述该步骤要解决的具体研究问题',
    purpose: '说明该步骤对最终结论的作用',
    dependencies: previous ? [previous] : [],
    source_scope: [...plan.value.source_scope],
    planned_tools: ['search_documents'],
    expected_output: '定义该步骤需要交付的结构化结果',
    verification_steps: ['检查关键结论是否有可追溯证据'],
    acceptance_criteria: ['至少一个可追溯证据'],
    max_searches: 3,
    status: 'pending',
    critical: true,
  })
}
</script>

<template>
  <section class="space-y-5">
    <div class="rounded-xl border border-primary-500/20 bg-primary-500/6 p-4 sm:p-5">
      <div class="mb-2 flex items-center justify-between gap-3">
        <label class="flex items-center gap-2 text-xs font-medium text-muted"><UIcon name="i-lucide-target" class="size-4 text-primary" />研究目标</label>
        <span class="text-xs text-dimmed">计划版本 v{{ plan.version }}</span>
      </div>
      <UTextarea v-if="editable" v-model="plan.objective" :disabled="busy" autoresize />
      <p v-else class="max-w-4xl text-base font-medium leading-7 text-highlighted">{{ plan.objective }}</p>
    </div>

    <ResearchSummaryAside :state="state" :plan="plan" :status-text="statusText" />

    <div>
      <div class="mb-3 flex items-center justify-between gap-3">
        <div>
          <h3 class="text-sm font-semibold text-highlighted">研究子任务</h3>
          <p class="mt-1 text-xs text-muted">按依赖顺序说明检索范围、工具、预期产物和证据检查。</p>
        </div>
        <UButton v-if="editable" size="xs" color="neutral" variant="soft" icon="i-lucide-plus" @click="addTask">新增</UButton>
      </div>

      <ol class="w-full divide-y divide-default border-y border-default">
        <li v-for="(task, index) in plan.tasks" :key="task.task_id" class="grid w-full gap-3 py-4 sm:grid-cols-[2rem_minmax(0,1fr)]">
          <span class="flex size-7 items-center justify-center rounded-full border border-primary-500/25 bg-primary-500/8 text-xs font-semibold text-primary">{{ index + 1 }}</span>
          <div class="min-w-0 w-full space-y-3">
            <UTextarea v-if="editable" v-model="task.question" class="w-full" :ui="{ root: 'w-full', base: 'w-full' }" :disabled="busy" autoresize />
            <p v-else class="w-full max-w-none break-words text-base font-medium leading-7 text-highlighted">{{ task.question }}</p>
            <div class="grid gap-3 sm:grid-cols-2">
              <UFormField class="min-w-0" label="任务目的"><UInput v-model="task.purpose" class="w-full" :disabled="!editable || busy" /></UFormField>
              <UFormField class="min-w-0" label="预期产物"><UInput v-model="task.expected_output" class="w-full" :disabled="!editable || busy" /></UFormField>
              <UFormField class="min-w-0" label="计划调用工具"><UInput class="w-full" :model-value="task.planned_tools?.join(', ')" :disabled="!editable || busy" @update:model-value="task.planned_tools = splitList($event)" /></UFormField>
              <UFormField class="min-w-0" label="检索来源"><UInput class="w-full" :model-value="task.source_scope?.join(', ')" :disabled="!editable || busy" @update:model-value="task.source_scope = splitList($event)" /></UFormField>
            </div>
            <div class="grid gap-3 sm:grid-cols-2">
              <div>
                <p class="mb-1.5 text-xs text-muted">证据检查</p>
                <ul class="space-y-1 text-xs text-toned">
                  <li v-for="item in task.verification_steps" :key="item" class="flex gap-2"><UIcon name="i-lucide-shield-check" class="mt-0.5 size-3.5 shrink-0 text-primary" />{{ item }}</li>
                </ul>
              </div>
              <div>
                <p class="mb-1.5 text-xs text-muted">完成标准</p>
                <ul class="space-y-1 text-xs text-toned">
                  <li v-for="item in task.acceptance_criteria" :key="item" class="flex gap-2"><UIcon name="i-lucide-check" class="mt-0.5 size-3.5 shrink-0 text-primary" />{{ item }}</li>
                </ul>
              </div>
            </div>
            <div class="flex flex-wrap items-center gap-2 text-xs text-dimmed">
              <span>最大检索 {{ task.max_searches ?? 3 }} 次</span>
              <span v-if="task.dependencies?.length">依赖 {{ task.dependencies.join('、') }}</span>
              <UButton v-if="editable && plan.tasks.length > 1" class="ms-auto" size="xs" color="error" variant="ghost" @click="plan.tasks.splice(index, 1)">删除</UButton>
            </div>
            <div v-if="task.tool_trace?.length" class="flex flex-wrap gap-1.5 border-t border-default pt-3">
              <UBadge v-for="(trace, traceIndex) in task.tool_trace" :key="`${trace.step}-${trace.tool}-${traceIndex}`" :color="trace.success ? 'neutral' : 'error'" variant="soft">
                {{ trace.tool }} · {{ trace.success ? `${trace.evidence_count || 0} 条证据` : '失败' }}<span v-if="trace.elapsed_ms"> · {{ trace.elapsed_ms }}ms</span>
              </UBadge>
            </div>
          </div>
        </li>
      </ol>
    </div>
  </section>
</template>
