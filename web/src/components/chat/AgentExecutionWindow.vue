<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'

const props = defineProps<{
  mode?: 'chat' | 'deep_research'
  stage?: string
  detail?: string
}>()

const researchState = ref<Record<string, any> | null>(null)
const stageLabels: Record<string, string> = {
  accepted: '接收问题', understanding: '理解与路由', retrieving: '检索知识与调用工具', evidence: '证据门禁与引用检查', generating: '生成回答', completed: '回答完成',
  awaiting_approval: '等待人工审批', ready: '等待执行', researching: '执行研究子任务', synthesizing: '整合研究报告', verifying: '核验报告', failed: '执行失败', cancelled: '已取消',
}

const currentMode = computed(() => researchState.value?.mode || props.mode || 'chat')
const currentStage = computed(() => researchState.value?.status || props.stage || 'accepted')
const currentLabel = computed(() => stageLabels[currentStage.value] || currentStage.value)
const tasks = computed(() => researchState.value?.plan?.tasks || [])
const completedCount = computed(() => tasks.value.filter((task: any) => task.status === 'succeeded').length)
const chatStages = ['understanding', 'retrieving', 'evidence', 'generating', 'completed']
const progress = computed(() => {
  if (currentStage.value === 'failed' || currentStage.value === 'cancelled') return 100
  if (currentMode.value === 'deep_research') {
    if (currentStage.value === 'completed') return 100
    if (tasks.value.length) return Math.round((completedCount.value / tasks.value.length) * 80) + (currentStage.value === 'synthesizing' ? 10 : currentStage.value === 'verifying' ? 15 : 0)
    return currentStage.value === 'awaiting_approval' ? 8 : 3
  }
  const index = chatStages.indexOf(currentStage.value)
  return index < 0 ? 5 : Math.round(((index + 1) / chatStages.length) * 100)
})

function update(event: Event) {
  researchState.value = (event as CustomEvent).detail
}

onMounted(() => window.addEventListener('agent-trace-update', update))
onBeforeUnmount(() => window.removeEventListener('agent-trace-update', update))
</script>

<template>
  <UPopover :content="{ align: 'end', sideOffset: 10 }">
    <button class="agent-trace-trigger min-w-44 rounded-xl border border-default bg-default/65 px-3 py-2 text-left shadow-sm backdrop-blur transition hover:border-primary-500/30" aria-label="查看 Agent 执行轨迹">
      <span class="flex items-center justify-between gap-3"><span class="min-w-0 truncate text-xs font-medium text-highlighted">Agent · {{ currentLabel }}</span><span class="text-[11px] tabular-nums text-muted">{{ progress }}%</span></span>
      <span class="mt-2 block h-1 overflow-hidden rounded-full bg-elevated"><span class="block h-full rounded-full bg-primary transition-[width] duration-500" :style="{ width: `${progress}%` }" /></span>
    </button>

    <template #content>
      <div class="w-[min(22rem,calc(100vw-2rem))] p-4">
        <div class="flex items-start justify-between gap-3">
          <div>
            <p class="text-sm font-semibold text-highlighted">Agent 执行轨迹</p>
            <p class="mt-1 text-xs text-muted">{{ currentMode === 'deep_research' ? 'Deep Research' : '普通问答' }} · {{ currentLabel }}</p>
          </div>
          <UBadge color="neutral" variant="soft">{{ currentMode === 'deep_research' ? `${completedCount}/${tasks.length || 0}` : '实时' }}</UBadge>
        </div>
        <div class="mt-4"><div class="mb-1.5 flex justify-between text-[11px] text-muted"><span>整体进度</span><span class="tabular-nums">{{ progress }}%</span></div><div class="h-1.5 overflow-hidden rounded-full bg-elevated"><div class="h-full rounded-full bg-primary transition-[width] duration-500" :style="{ width: `${progress}%` }" /></div></div>

        <div v-if="currentMode === 'deep_research' && tasks.length" class="mt-4 max-h-80 space-y-3 overflow-y-auto pr-1">
          <div v-for="(task, index) in tasks" :key="task.task_id" class="flex gap-3">
            <span class="mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full border border-default text-[10px]" :class="task.status === 'succeeded' ? 'border-primary-500/40 bg-primary-500/10 text-primary' : 'text-muted'">{{ Number(index) + 1 }}</span>
            <div class="min-w-0">
              <p class="line-clamp-2 text-xs font-medium text-highlighted">{{ task.question }}</p>
              <p class="mt-1 truncate text-[11px] text-muted">{{ task.tool_trace?.length ? task.tool_trace.map((item: any) => `${item.tool}${item.success ? ' ✓' : ' ×'}`).join(' · ') : task.planned_tools?.join(' · ') || '等待工具调度' }}</p>
            </div>
          </div>
        </div>
        <ol v-else class="mt-4 space-y-3 text-xs">
          <li v-for="item in chatStages" :key="item" class="flex items-center gap-2" :class="item === currentStage ? 'font-medium text-highlighted' : 'text-muted'">
            <span class="size-1.5 rounded-full" :class="item === currentStage ? 'bg-primary' : 'bg-default'" />{{ stageLabels[item] }}
          </li>
        </ol>
        <p v-if="detail" class="mt-4 border-t border-default pt-3 text-xs text-muted">{{ detail }}</p>
      </div>
    </template>
  </UPopover>
</template>
