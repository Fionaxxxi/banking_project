<script setup lang="ts">
defineProps<{
  state: Record<string, any>
  plan: Record<string, any> | null
  statusText: string
}>()

</script>

<template>
  <aside class="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
    <div class="rounded-xl border border-primary-500/20 bg-primary-500/6 p-4">
      <div class="flex items-center gap-2 text-xs text-muted"><UIcon name="i-lucide-activity" class="size-4 text-primary" />当前状态</div>
      <p class="mt-2 text-sm font-semibold text-highlighted">{{ statusText }}</p>
    </div>
    <div class="rounded-xl border border-default bg-elevated/35 p-4">
      <div class="flex items-center gap-2 text-xs text-muted"><UIcon name="i-lucide-gauge" class="size-4 text-primary" />检索预算</div>
      <p class="mt-2 text-lg font-semibold tabular-nums text-highlighted">{{ state.budget_usage?.consumed_searches || 0 }} <span class="text-xs font-normal text-muted">/ {{ state.budget_usage?.approved_searches || plan?.max_total_searches || 0 }} 次</span></p>
    </div>
    <div class="rounded-xl border border-default bg-elevated/35 p-4">
      <div class="flex items-center gap-2 text-xs text-muted"><UIcon name="i-lucide-workflow" class="size-4 text-primary" />并行任务</div>
      <p class="mt-2 text-lg font-semibold tabular-nums text-highlighted">{{ plan?.max_parallel_tasks || 1 }} <span class="text-xs font-normal text-muted">个</span></p>
    </div>
    <div class="min-w-0 rounded-xl border border-default bg-elevated/35 p-4">
      <div class="flex items-center gap-2 text-xs text-muted"><UIcon name="i-lucide-database" class="size-4 text-primary" />知识来源</div>
      <div class="mt-2 flex flex-wrap gap-1.5"><UBadge v-for="source in (plan?.source_scope?.length ? plan.source_scope : ['本地知识库'])" :key="source" color="neutral" variant="soft">{{ source }}</UBadge></div>
    </div>
  </aside>
</template>
