<script setup lang="ts">
import { computed } from 'vue'
import type { ChunkCitation } from './tool/Sources.vue'

interface RetrievalMetrics {
  requested_top_k?: number
  accepted_count?: number
  cited_count?: number
  hit_rate?: number
  citation_utilization?: number
  retrieval_mode?: string
  source_hits?: Record<string, number>
  source_documents?: Record<string, number>
  retrieval_ms?: number
}

const props = defineProps<{ metrics: RetrievalMetrics, citations?: ChunkCitation[] }>()

const labels: Record<string, string> = {
  local: '本地知识库', attachment: '上传附件', confluence: 'Confluence', feishu: '飞书知识库', web: '互联网'
}

function classify(citation: ChunkCitation): string {
  const url = (citation.source_url || '').toLowerCase()
  const docId = (citation.doc_id || '').toLowerCase()
  if (url.includes('atlassian.net') || url.includes('confluence')) return 'confluence'
  if (url.includes('feishu.cn') || url.includes('larksuite.com') || docId.startsWith('feishu-')) return 'feishu'
  if (url.startsWith('upload://') || docId.startsWith('upload-')) return 'attachment'
  if ((url.startsWith('http://') || url.startsWith('https://')) && !url.startsWith('https://local-document')) return 'web'
  return 'local'
}

const sourceHits = computed(() => {
  const values: Record<string, number> = { local: 0, attachment: 0, confluence: 0, feishu: 0, web: 0 }
  if (props.metrics.source_hits) Object.assign(values, props.metrics.source_hits)
  else for (const citation of props.citations || []) {
    const key = classify(citation)
    values[key] = (values[key] ?? 0) + 1
  }
  return values
})

const totalSourceHits = computed(() => Object.values(sourceHits.value).reduce((sum, value) => sum + value, 0))
const hitPercent = computed(() => Math.round(Math.max(0, Math.min(1, props.metrics.hit_rate || 0)) * 100))
const sourceRows = computed(() => Object.entries(sourceHits.value)
  .filter(([, count]) => count > 0)
  .map(([key, count]) => ({ key, label: labels[key] || key, count, percent: totalSourceHits.value ? Math.round(count / totalSourceHits.value * 100) : 0 })))
</script>

<template>
  <div class="my-2 rounded-lg border border-default bg-muted/20 p-3 text-xs">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex items-center gap-2 font-medium text-highlighted">
        <UIcon name="i-lucide-database-zap" class="size-4 text-primary" />
        <span>知识库命中参考</span>
        <UTooltip text="命中率 = 合格检索结果数 / 请求 top_k；来源占比按回答采用的引用分块统计，不代表答案准确率。">
          <UIcon name="i-lucide-circle-help" class="size-3.5 text-dimmed" />
        </UTooltip>
      </div>
      <span class="font-semibold text-primary">{{ hitPercent }}%</span>
    </div>
    <div class="mt-2 h-1.5 overflow-hidden rounded-full bg-elevated">
      <div class="h-full rounded-full bg-primary transition-all duration-500" :style="{ width: `${hitPercent}%` }" />
    </div>
    <div class="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-dimmed">
      <span>合格命中 {{ metrics.accepted_count || 0 }}/{{ metrics.requested_top_k || 0 }}</span>
      <span>回答采用 {{ metrics.cited_count || 0 }} 条</span>
      <span v-if="metrics.retrieval_mode">{{ metrics.retrieval_mode }}</span>
      <span v-if="metrics.retrieval_ms !== undefined">{{ Math.round(metrics.retrieval_ms) }} ms</span>
    </div>
    <div v-if="sourceRows.length" class="mt-2 grid gap-1.5 sm:grid-cols-2">
      <div v-for="row in sourceRows" :key="row.key" class="flex items-center gap-2">
        <span class="w-20 shrink-0 truncate text-muted">{{ row.label }}</span>
        <div class="h-1 flex-1 overflow-hidden rounded bg-elevated">
          <div class="h-full rounded bg-primary/70" :style="{ width: `${row.percent}%` }" />
        </div>
        <span class="w-14 text-right text-dimmed">{{ row.count }}条 {{ row.percent }}%</span>
      </div>
    </div>
    <p v-else class="mt-2 text-dimmed">本次回答未采用知识库引用。</p>
  </div>
</template>
