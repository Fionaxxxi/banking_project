<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { $fetch } from 'ofetch'
import ResearchApprovalCard from '../../components/chat/ResearchApprovalCard.vue'

const items = ref<any[]>([])
const selected = ref<any | null>(null)
const loading = ref(false)

async function load() {
  loading.value = true
  try { items.value = await $fetch('/api/research/approvals') } finally { loading.value = false }
}
async function open(item: any) {
  const detail: any = await $fetch(`/api/research/${encodeURIComponent(item.research_id)}/approval`)
  selected.value = { researchId: item.research_id, status: detail.status, approvalStage: detail.approval_stage, approvalRequestId: detail.approval_request_id, plan: detail.plan }
}
onMounted(load)
</script>

<template>
  <main class="mx-auto w-full max-w-5xl overflow-y-auto p-6">
    <div class="mb-6 flex items-center justify-between"><div><p class="text-xs uppercase tracking-widest text-zinc-500">Deep Research</p><h1 class="text-2xl font-semibold">审批待办</h1></div><UButton color="neutral" variant="soft" :loading="loading" @click="load">刷新</UButton></div>
    <div v-if="!items.length && !loading" class="rounded-xl border border-zinc-700 p-8 text-center text-zinc-400">当前没有需要你处理的研究审批。</div>
    <div v-else class="grid gap-3">
      <button v-for="item in items" :key="item.research_id" class="rounded-xl border border-zinc-700 p-4 text-left hover:border-emerald-500/50" @click="open(item)">
        <div class="flex justify-between gap-3"><span class="font-medium">{{ item.query }}</span><UBadge :color="item.approval_overdue ? 'warning' : 'neutral'">{{ item.approval_stage }}</UBadge></div>
        <p class="mt-2 text-xs text-zinc-400">创建人：{{ item.creator_user_id }} · 部门：{{ item.department_id || '-' }} · 截止：{{ new Date(item.approval_expires_at).toLocaleString() }}</p>
      </button>
    </div>
    <ResearchApprovalCard v-if="selected" :data="selected" />
  </main>
</template>
