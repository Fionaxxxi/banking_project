<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { $fetch } from 'ofetch'
import ResearchApprovalCard from '../../components/chat/ResearchApprovalCard.vue'

const items = ref<any[]>([])
const selected = ref<any | null>(null)
const loading = ref(false)
const loadError = ref('')

async function load() {
  loading.value = true
  loadError.value = ''
  try {
    items.value = await $fetch('/api/research/approvals')
  } catch (error: any) {
    items.value = []
    const status = Number(error?.statusCode || error?.response?.status || 0)
    const detail = String(error?.data?.message || '')
    loadError.value = status === 401
      ? '登录后即可查看你有权处理的研究审批。'
      : detail && !['HTTPError', 'FetchError'].includes(detail)
        ? detail
        : '暂时无法连接审批服务，请确认 Agent 已启动后重试。'
  } finally {
    loading.value = false
  }
}
async function open(item: any) {
  const detail: any = await $fetch(`/api/research/${encodeURIComponent(item.research_id)}/approval`)
  selected.value = { researchId: item.research_id, status: detail.status, approvalStage: detail.approval_stage, approvalRequestId: detail.approval_request_id, plan: detail.plan }
}
onMounted(load)
</script>

<template>
  <main class="mx-auto w-full max-w-7xl overflow-y-auto px-4 py-6 sm:px-6 lg:px-8">
    <div class="mb-8 flex items-start justify-between gap-4">
      <div>
        <h1 class="text-2xl font-semibold tracking-tight text-highlighted">研究审批</h1>
        <p class="mt-1 text-sm text-muted">查看研究计划、证据和报告，只处理需要你决策的内容。</p>
      </div>
      <UButton color="neutral" variant="outline" icon="i-lucide-refresh-cw" :loading="loading" @click="load">刷新</UButton>
    </div>

    <div v-if="loading && !items.length" class="flex justify-center py-20">
      <UIcon name="i-lucide-loader-circle" class="size-7 animate-spin text-primary" />
    </div>
    <div v-else-if="loadError" class="rounded-2xl border border-default px-6 py-14 text-center">
      <div class="mx-auto flex size-11 items-center justify-center rounded-full bg-elevated text-muted"><UIcon name="i-lucide-cloud-off" class="size-5" /></div>
      <h2 class="mt-4 text-sm font-medium text-highlighted">审批任务加载失败</h2>
      <p class="mt-1 text-sm text-muted">{{ loadError }}</p>
      <UButton class="mt-5" color="neutral" variant="outline" :loading="loading" @click="load">重新加载</UButton>
    </div>
    <div v-else-if="!items.length" class="rounded-2xl border border-dashed border-default px-6 py-16 text-center">
      <div class="mx-auto flex size-11 items-center justify-center rounded-full bg-elevated text-muted">
        <UIcon name="i-lucide-check-check" class="size-5" />
      </div>
      <h2 class="mt-4 text-sm font-medium text-highlighted">暂无待审批任务</h2>
      <p class="mt-1 text-sm text-muted">新的研究计划或证据需要确认时，会显示在这里。</p>
    </div>
    <div v-else class="grid items-start gap-6 lg:grid-cols-[20rem_minmax(0,1fr)]">
      <section class="overflow-hidden border-r border-default bg-default/40">
        <div class="border-b border-default px-4 py-3">
          <p class="text-sm font-medium text-highlighted">待处理</p>
          <p class="text-xs text-muted">共 {{ items.length }} 项</p>
        </div>
        <div class="max-h-[calc(100vh-14rem)] overflow-y-auto p-2">
          <button
            v-for="item in items"
            :key="item.research_id"
            class="relative mb-1 w-full rounded-xl px-3 py-3 text-left transition hover:bg-elevated/70"
            :class="selected?.researchId === item.research_id ? 'bg-elevated' : ''"
            @click="open(item)"
          >
            <span v-if="selected?.researchId === item.research_id" class="absolute inset-y-3 left-0 w-0.5 rounded-full bg-primary-500" />
            <div class="flex items-start justify-between gap-3">
              <span class="line-clamp-2 text-sm font-medium text-highlighted">{{ item.query }}</span>
              <UBadge :color="item.approval_overdue ? 'warning' : 'neutral'" variant="soft" size="sm">{{ item.approval_stage }}</UBadge>
            </div>
            <p class="mt-2 truncate text-xs text-muted">{{ item.creator_user_id }} · {{ item.department_id || '未分配部门' }}</p>
            <p class="mt-1 text-xs text-dimmed">截止 {{ new Date(item.approval_expires_at).toLocaleString() }}</p>
          </button>
        </div>
      </section>

      <section class="min-w-0">
        <ResearchApprovalCard v-if="selected" :data="selected" />
        <div v-else class="rounded-2xl border border-dashed border-default px-6 py-20 text-center">
          <UIcon name="i-lucide-mouse-pointer-click" class="mx-auto size-6 text-muted" />
          <p class="mt-3 text-sm text-muted">从左侧选择一个审批任务查看详情</p>
        </div>
      </section>
    </div>
  </main>
</template>
