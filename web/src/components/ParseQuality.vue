<script setup lang="ts">
import { ref, computed, watch, onUnmounted } from 'vue'
import { $fetch } from 'ofetch'
import { useCsrf } from '../composables/useCsrf'
const props = defineProps<{ documentId: string, versionId: string, chunkId?: string, readOnly?: boolean, regions?: { page_number: number, bbox: number[] }[] }>()
const data = ref<any>(null), error = ref(''), busy = ref(false), reason = ref(''), notice = ref('')
const decisions = ref<Record<string, string>>({}), corrections = ref<Record<string, string>>({})
const page = ref(1), tableIndex = ref(0), offset = ref(0), blobUrl = ref('')
const { csrf, headerName } = useCsrf()
let generation = 0
const root = computed(() => `/api/knowledge/documents/${encodeURIComponent(props.documentId)}/versions/${encodeURIComponent(props.versionId)}`)
const table = computed(() => data.value?.result.tables[tableIndex.value])
const cells = computed(() => table.value?.cells.slice(offset.value, offset.value + 50) || [])
const labels: Record<string, string> = { accepted: '质量通过', review: '表格待复核', rejected: '结构化结果不采用', needs_review: '待复核', published: '已发布', writing: '正在保存', failed: '解析失败', processed: '已处理', budget_exceeded: '超出处理预算' }
const completeDecisions = computed(() => (data.value?.result.tables || []).every((t: any) => t.acceptance !== 'review' || decisions.value[t.table_id]))
async function load() {
  const current = ++generation
  data.value = null; error.value = ''; notice.value = ''; decisions.value = {}; corrections.value = {}; reason.value = ''
  try {
    const result = await $fetch<any>(`${root.value}/parse`, { query: props.chunkId ? { chunk_id: props.chunkId } : undefined })
    if (current !== generation) return
    if (props.readOnly) result.can_approve = false
    data.value = result; page.value = result.selected_regions?.[0]?.page_number || props.regions?.[0]?.page_number || 1; tableIndex.value = 0; offset.value = 0
    await preview()
  } catch (cause: any) { if (current === generation) error.value = cause?.status === 404 ? '此版本暂无可用的 M2 解析结果。' : '来源暂不可访问，或权限已改变。' }
}
async function preview() {
  if (blobUrl.value) URL.revokeObjectURL(blobUrl.value)
  blobUrl.value = ''
  if (!data.value?.result.pages.find((p: any) => p.page_number === page.value)?.preview_ref) return
  const expected = generation
  try {
    const response = await fetch(`${root.value}/previews/${page.value}`, { cache: 'no-store' })
    if (!response.ok) throw new Error('Preview unavailable')
    const image = await response.blob()
    if (expected === generation) blobUrl.value = URL.createObjectURL(image)
  } catch { error.value = '预览已失效或不再可访问。' }
}
async function decide(decision: string) {
  busy.value = true; error.value = ''
  try {
    const result = await $fetch<any>(`${root.value}/review`, { method: 'POST', headers: { [headerName]: csrf() }, body: {
      run_id: data.value.result.parse_run_id, expected_projection_hash: data.value.projection_hash,
      decision, reason: reason.value, table_decisions: decisions.value, corrections: corrections.value
    } })
    await load(); notice.value = result.status === 'queued' ? '复核已记录，正在构建候选索引。发布前继续使用旧版本。' : '已拒绝此候选，旧版本保持可用。'
  } catch (cause: any) { error.value = cause?.data?.detail || '复核未保存，请刷新后重试。' }
  finally { busy.value = false }
}
function regionStyle(box: number[]) { return { left: `${box[0]! * 100}%`, top: `${box[1]! * 100}%`, width: `${(box[2]! - box[0]!) * 100}%`, height: `${(box[3]! - box[1]!) * 100}%` } }
watch(() => [props.documentId, props.versionId], load, { immediate: true })
watch(page, preview)
onUnmounted(() => { generation++; if (blobUrl.value) URL.revokeObjectURL(blobUrl.value) })
</script>

<template>
  <section aria-label="解析质量与原文定位" class="space-y-4 border-t border-default py-5">
    <h3 class="font-medium text-highlighted">解析质量与原文定位</h3>
    <p v-if="error" role="alert" class="text-sm text-error">{{ error }}</p>
    <p v-if="notice" role="status" class="text-sm text-muted">{{ notice }}</p>
    <template v-if="data">
      <p class="text-sm">{{ labels[data.status] || data.status }} · {{ data.result.total_pages == null ? '原生段落／单元格定位，无固定页码' : `${data.result.processed_pages.length}/${data.result.total_pages} 页已处理` }}</p>
      <div v-if="data.result.pages.length" class="flex flex-wrap items-center gap-3">
        <label class="text-sm">页码 <select v-model.number="page" class="rounded border border-default bg-default p-1"><option v-for="p in data.result.pages" :key="p.page_number" :value="p.page_number">{{ p.page_number }} · {{ labels[p.status] || p.status }}</option></select></label>
        <a :href="`${root}/source#page=${page}`" target="_blank" rel="noopener" class="text-sm underline">查看原件</a>
      </div>
      <div v-if="blobUrl" class="relative w-full max-w-3xl overflow-hidden border border-default">
        <img :src="blobUrl" :alt="`原文第 ${page} 页`" class="block w-full" />
        <template v-for="(region, i) in (data.selected_regions?.length ? data.selected_regions : regions) || []" :key="i"><div v-if="region.page_number === page" class="pointer-events-none absolute border-2 border-primary bg-primary/10" :style="regionStyle(region.bbox)" /></template>
      </div>
      <details><summary class="cursor-pointer text-sm">页面诊断与 OCR 记录</summary><div v-for="p in data.result.pages" :key="p.page_number" class="mt-2 text-xs"><strong>第 {{ p.page_number }} 页</strong><pre class="overflow-x-auto whitespace-pre-wrap">{{ JSON.stringify(p.diagnostics, null, 2) }}</pre></div></details>
      <div v-if="data.result.tables.length" class="space-y-3">
        <label class="text-sm">表格 <select v-model.number="tableIndex" class="max-w-full rounded border border-default bg-default p-1" @change="offset = 0"><option v-for="(t, i) in data.result.tables" :key="t.table_id" :value="i">{{ Number(i) + 1 }} · {{ t.row_count }} 行 × {{ t.column_count }} 列 · {{ labels[t.acceptance] }}</option></select></label>
        <p class="text-xs text-muted">结构评分不等于数字正确概率。原始提取与标准化结果分别展示；未通过的表格不用于确定性结构化取数。</p>
        <p class="text-xs">{{ table.quality_evidence.warnings.join(' · ') || '结构检查未发现异常' }}</p>
        <div class="overflow-x-auto"><table class="w-full text-left text-sm"><thead><tr><th class="p-2">位置</th><th class="p-2">原始提取</th><th class="p-2">标准化值</th><th v-if="data.can_approve" class="p-2">核对原件后修订</th></tr></thead><tbody><tr v-for="cell in cells" :key="cell.cell_id" class="border-t border-default"><td class="p-2">{{ cell.source_ref }}</td><td class="p-2">{{ cell.raw_text || '（空）' }}</td><td class="p-2">{{ cell.normalized_value ?? '未确认' }}</td><td v-if="data.can_approve" class="p-2"><input :aria-label="`修订 ${cell.source_ref}`" class="w-40 rounded border border-default bg-default p-1" :value="corrections[cell.cell_id] ?? cell.raw_text" @change="corrections[cell.cell_id] = ($event.target as HTMLInputElement).value" /></td></tr></tbody></table></div>
        <div class="flex items-center gap-3 text-xs"><UButton size="xs" variant="ghost" :disabled="offset === 0" @click="offset = Math.max(0, offset - 50)">上一组</UButton><span>{{ offset + 1 }}–{{ Math.min(offset + 50, table.cells.length) }} / {{ table.cells.length }} 单元格</span><UButton size="xs" variant="ghost" :disabled="offset + 50 >= table.cells.length" @click="offset += 50">下一组</UButton></div>
      </div>
      <form v-if="data.can_approve" class="space-y-3 rounded border border-default p-4" @submit.prevent="decide('approve')">
        <h4 class="text-sm font-medium">复核此候选版本</h4><p class="text-xs text-muted">请先核对原件。修订、复核人和原因将保留在审计记录中。</p>
        <label v-for="t in data.result.tables.filter((t: any) => t.acceptance === 'review')" :key="t.table_id" class="flex flex-wrap items-center gap-2 text-sm">表格 {{ data.result.tables.indexOf(t) + 1 }}<select v-model="decisions[t.table_id]" required class="rounded border border-default bg-default p-1"><option value="">请选择复核结论</option><option value="accepted">核对后采用</option><option value="rejected">不采用结构化结果</option></select></label>
        <label class="flex flex-col gap-2 text-sm">复核原因<textarea v-model="reason" required minlength="5" maxlength="2000" rows="3" class="rounded border border-default bg-default p-2" /></label>
        <div class="flex flex-wrap gap-3"><UButton type="submit" :disabled="busy || reason.trim().length < 5 || !completeDecisions">确认复核并构建索引</UButton><UButton color="error" variant="ghost" :disabled="busy || reason.trim().length < 5" @click="decide('reject')">拒绝此候选</UButton></div>
      </form>
      <p v-else-if="data.result.failed_pages.length" class="text-sm text-error">存在未成功处理的页面，不能复核放行。请修复原件或处理条件后上传新版本。</p>
      <details v-if="data.reviews.length"><summary class="cursor-pointer text-sm">复核记录</summary><p v-for="r in data.reviews" :key="r.review_id" class="mt-2 text-xs">{{ r.actor_id }} · {{ r.created_at }} · {{ r.decision }} · {{ r.reason }}</p></details>
    </template>
  </section>
</template>
