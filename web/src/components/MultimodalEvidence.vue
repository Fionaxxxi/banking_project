<script setup lang="ts">
import { ref, onMounted, onUnmounted, watch } from 'vue'
import { $fetch } from 'ofetch'
import { useCsrf } from '../composables/useCsrf'
const props = defineProps<{ documentId: string, versionId: string }>()
const { csrf, headerName } = useCsrf()
const page = ref(1), bbox = ref([0, 0, 1, 1]), question = ref('Describe the visible financial trends and any limitations.'), metric = ref(''), period = ref('')
const status = ref(''), error = ref(''), busy = ref(false), jobId = ref(''), result = ref<any>(null), candidates = ref<any[]>([]), chosen = ref<string[]>([]), operation = ref('difference'), calculation = ref<any>(null)
const kid = ref(''), consent = ref<any>(null), consentChecked = ref(false), previewUrl = ref(''), currentVersion = ref(false)
let stopped = false
let dragStart: number[] | null = null, previewGeneration = 0
const headers = () => ({ [headerName]: csrf() })
function message(e: any) { return e?.data?.detail || '请求未完成，请确认来源权限、外发授权和模型服务后重试。' }
async function initialize() {
  try {
    const document = await $fetch<any>(`/api/knowledge/documents/${props.documentId}`)
    currentVersion.value = document.source.document_version_id === props.versionId
    kid.value = document.source.knowledge_base_id
    consent.value = await $fetch(`/api/knowledge/libraries/${kid.value}/vision-policy`)
    await loadPreview()
  } catch (e) { error.value = message(e) }
}
async function loadPreview() {
  const generation = ++previewGeneration
  if (previewUrl.value) URL.revokeObjectURL(previewUrl.value)
  previewUrl.value = ''
  try {
    const response = await fetch(`/api/knowledge/documents/${props.documentId}/versions/${props.versionId}/previews/${page.value}`, { cache: 'no-store' })
    if (response.ok) { const image = await response.blob(); if (generation === previewGeneration && !stopped) previewUrl.value = URL.createObjectURL(image) }
  } catch { /* Native Office documents have no fixed page preview. */ }
}
async function updateConsent(allowed: boolean) {
  try {
    consent.value = await $fetch(`/api/knowledge/libraries/${kid.value}/vision-policy`, { method: 'PUT', headers: headers(), body: { remote_allowed: allowed, expected_revision: consent.value.revision } })
    consentChecked.value = false
  } catch (e) { error.value = message(e) }
}
function point(e: PointerEvent) {
  const rect = (e.currentTarget as HTMLElement).getBoundingClientRect()
  return [Math.min(1, Math.max(0, (e.clientX - rect.left) / rect.width)), Math.min(1, Math.max(0, (e.clientY - rect.top) / rect.height))].map(value => Math.round(value * 10000) / 10000)
}
function beginRegion(e: PointerEvent) { dragStart = point(e); (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId) }
function endRegion(e: PointerEvent) {
  if (!dragStart) return
  const end = point(e), start = dragStart; dragStart = null
  if (Math.abs(end[0]! - start[0]!) > .01 && Math.abs(end[1]! - start[1]!) > .01) bbox.value = [Math.min(start[0]!, end[0]!), Math.min(start[1]!, end[1]!), Math.max(start[0]!, end[0]!), Math.max(start[1]!, end[1]!)]
}
async function analyze() {
  busy.value = true; error.value = ''; result.value = null; status.value = '正在提交区域分析…'
  try {
    const queued = await $fetch<any>(`/api/knowledge/documents/${props.documentId}/inspect`, { method: 'POST', headers: headers(), body: { page: page.value, bbox: bbox.value, question: question.value, idempotency_key: crypto.randomUUID() } })
    jobId.value = queued.job_id
    while (!stopped) {
      const job = await $fetch<any>(`/api/jobs/${jobId.value}`)
      status.value = ({ queued: '排队中', running: '正在分析所选区域', cancelled: '已取消', failed: '分析失败' } as Record<string, string>)[job.status] || job.status
      if (job.status === 'succeeded') { result.value = await $fetch(`/api/knowledge/derived/${queued.analysis_id}`); status.value = '分析完成，结果待复核'; break }
      if (['failed', 'cancelled'].includes(job.status)) { if (job.status === 'failed') error.value = job.error_message || '分析失败'; break }
      await new Promise(resolve => setTimeout(resolve, 1000))
    }
  } catch (e) { error.value = message(e) }
  finally { busy.value = false }
}
async function cancel() {
  try { await $fetch(`/api/jobs/${jobId.value}/cancel`, { method: 'POST', headers: headers() }); status.value = '正在取消…' }
  catch (e) { error.value = message(e) }
}
async function queryCells() {
  error.value = ''; calculation.value = null; chosen.value = []
  try {
    const data = await $fetch<any>(`/api/knowledge/documents/${props.documentId}/cells`, { method: 'POST', headers: headers(), body: { metric: metric.value, period: period.value || null } })
    candidates.value = data.candidates
    status.value = data.total_candidates ? `找到 ${data.total_candidates} 个候选，请核对指标、期间和单位后按顺序选择操作数。${data.truncated ? '结果已截断，请缩小查询范围。' : ''}` : '未找到已接受的数值单元格。'
  } catch (e) { error.value = message(e) }
}
async function compute() {
  try { calculation.value = await $fetch('/api/knowledge/calculations', { method: 'POST', headers: headers(), body: { operation: operation.value, evidence_ids: chosen.value } }) }
  catch (e) { error.value = message(e) }
}
onMounted(initialize)
watch(page, () => { bbox.value = [0, 0, 1, 1]; loadPreview() })
onUnmounted(() => { stopped = true; previewGeneration++; if (previewUrl.value) URL.revokeObjectURL(previewUrl.value) })
</script>
<template>
  <section class="space-y-4 border-t border-default py-6" aria-label="区域分析与证据计算">
    <h2 class="text-lg font-semibold text-highlighted">区域分析与证据计算</h2>
    <p class="max-w-prose text-sm text-muted">视觉解释需要复核，不作为原始数值证据。精确计算仅采用已接受的单元格；原件更新或权限撤销后，派生结果随之失效。</p>
    <p v-if="!currentVersion" class="text-sm text-muted">只有当前已发布版本可执行新的区域分析与计算，请从知识库打开最新版本。</p>
    <details class="border-b border-default pb-4"><summary class="cursor-pointer font-medium">分析 PDF 或图片区域</summary>
      <form class="mt-4 space-y-4" @submit.prevent="analyze">
        <p class="text-sm text-muted">分析会把所选区域发送给已配置的视觉模型，须先由知识库所有者或企业管理员允许外发。单次最多 400 万像素、700 输出 token、90 秒；每天最多 20 次预留，失败请求也保留预算记录。</p>
        <div v-if="consent" class="space-y-2 text-sm"><template v-if="!consent.remote_allowed"><label class="flex items-start gap-2"><input v-model="consentChecked" type="checkbox" class="mt-1" />我允许将本知识库中选定的 PDF／图片区域发送给视觉模型服务。</label><UButton variant="outline" :disabled="!consentChecked" @click="updateConsent(true)">保存外发授权</UButton></template><div v-else class="flex flex-wrap items-center gap-3"><span>本知识库已允许区域外发</span><UButton variant="ghost" @click="updateConsent(false)">撤销外发授权</UButton></div></div>
        <div class="flex flex-wrap gap-3"><label class="text-sm">页码 <input v-model.number="page" type="number" min="1" max="10000" required class="w-20 rounded border border-default bg-default p-2" /></label>
          <label v-for="(label, index) in ['左边界', '上边界', '右边界', '下边界']" :key="label" class="text-sm">{{ label }}<input v-model.number="bbox[index]" type="number" min="0" max="1" step="any" required class="ml-1 w-20 rounded border border-default bg-default p-2" /></label></div>
        <p class="text-xs text-muted">边界按显示页面的比例填写：0 为左／上，1 为右／下。默认分析整页。</p>
        <div v-if="previewUrl" class="relative max-w-3xl touch-none select-none overflow-hidden border border-default" @pointerdown="beginRegion" @pointerup="endRegion" @pointercancel="dragStart = null"><img :src="previewUrl" alt="拖动选择分析区域；也可用上方四个边界输入框精确选择" draggable="false" class="block w-full" /><div class="pointer-events-none absolute border-2 border-primary bg-primary/10" :style="{ left: `${bbox[0]! * 100}%`, top: `${bbox[1]! * 100}%`, width: `${(bbox[2]! - bbox[0]!) * 100}%`, height: `${(bbox[3]! - bbox[1]!) * 100}%` }" /></div>
        <label class="flex max-w-prose flex-col gap-2 text-sm">分析问题（英文）<textarea v-model="question" required minlength="3" maxlength="2000" rows="3" class="rounded border border-default bg-default p-2" /></label>
        <div class="flex gap-3"><UButton type="submit" :disabled="busy || !currentVersion || !consent?.remote_allowed">分析区域</UButton><UButton v-if="busy && jobId" variant="ghost" @click="cancel">取消分析</UButton></div>
      </form>
    </details>
    <form class="flex flex-wrap items-end gap-3" @submit.prevent="queryCells">
      <label class="flex flex-col gap-1 text-sm">财务指标<input v-model="metric" required maxlength="256" placeholder="例如 Revenue" class="rounded border border-default bg-default p-2" /></label>
      <label class="flex flex-col gap-1 text-sm">期间（可选）<input v-model="period" maxlength="64" placeholder="例如 2025" class="w-32 rounded border border-default bg-default p-2" /></label>
      <UButton type="submit" variant="outline" :disabled="!currentVersion">查询单元格</UButton>
    </form>
    <p v-if="status" role="status" class="text-sm">{{ status }}</p><p v-if="error" role="alert" class="break-words text-sm text-error">{{ error }}</p>
    <div v-if="candidates.length" class="space-y-3">
      <label v-for="cell in candidates" :key="cell.evidence_id" class="flex items-start gap-2 border-b border-default py-2 text-sm"><input v-model="chosen" type="checkbox" :value="cell.evidence_id" class="mt-1" /><span class="min-w-0 break-words">{{ cell.metric }} · {{ cell.period || '期间未知' }} · {{ cell.raw_text }} {{ cell.unit?.label || '单位未知，不能计算' }}<span class="block text-xs text-muted">{{ cell.source_ref }} · {{ cell.column_header_path.join(' / ') }}</span></span></label>
      <div class="flex flex-wrap gap-3"><label class="text-sm">运算<select v-model="operation" class="ml-2 rounded border border-default bg-default p-2"><option value="difference">第一个 − 第二个</option><option value="sum">求和</option><option value="mean">平均值</option><option value="ratio">第一个 ÷ 第二个</option><option value="percent_change">第一个到第二个的变化率</option><option value="percentage_points">第二个 − 第一个（百分点）</option></select></label><UButton :disabled="chosen.length < 2" @click="compute">计算 {{ chosen.length }} 个操作数</UButton></div>
    </div>
    <div v-if="calculation" class="space-y-2 border-t border-default pt-4"><h3 class="font-medium">派生计算结果</h3><p class="text-lg tabular-nums">{{ calculation.result }} {{ calculation.unit.label }}</p><p class="text-sm">按选择顺序计算，保留 {{ calculation.rounding.decimal_places }} 位小数，四舍五入。</p><p v-for="operand in calculation.operands" :key="operand.evidence_id" class="text-xs">{{ operand.metric }} · {{ operand.period }} · {{ operand.raw_text }} {{ operand.unit.label }} · {{ operand.source_ref }}</p></div>
    <div v-if="result" class="max-w-prose space-y-3 border-t border-default pt-4"><h3 class="font-medium">视觉解释 · 待复核</h3><ul class="list-disc space-y-1 pl-5 text-sm"><li v-for="item in result.observations" :key="item">{{ item }}</li></ul><p class="whitespace-pre-wrap text-sm">{{ result.interpretation }}</p><p v-for="item in result.limitations" :key="item" class="text-sm text-muted">{{ item }}</p><p class="text-xs text-muted">{{ result.model_id }} · 第 {{ result.input_region.page_number }} 页 · {{ result.usage.actual_pixels }} 像素</p></div>
  </section>
</template>
