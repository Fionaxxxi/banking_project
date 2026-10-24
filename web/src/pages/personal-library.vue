<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { $fetch } from 'ofetch'
import { useCsrf } from '../composables/useCsrf'
const { csrf, headerName } = useCsrf()
const api = $fetch.create({ onRequest({ options }) { const headers = new Headers(options.headers); headers.set(headerName, csrf()); options.headers = headers } })
type Library = { knowledge_base_id: string, name: string, source_scope: string, revision: number }
type Document = { document_id: string, title: string, active_version: number }
const libraries = ref<Library[]>([]), documents = ref<Document[]>([])
const selected = ref(''), name = ref(''), error = ref(''), notice = ref(''), busy = ref(false)
const query = ref(''), answer = ref(''), citations = ref<any[]>([]), versions = ref<any[]>([])
const renameValue = ref(''), editingLibrary = ref(false)
const qualityDocument = ref(''), qualityVersion = ref(''), qualityRegions = ref<any[]>([])
let session = ''
async function load() {
  libraries.value = (await api<{ items: Library[] }>('/api/knowledge/libraries')).items.filter(library => library.source_scope === 'personal')
  if (!selected.value && libraries.value.length) selected.value = libraries.value[0]!.knowledge_base_id
  if (selected.value) documents.value = (await api<{ items: Document[] }>(`/api/knowledge/libraries/${selected.value}/documents`)).items
}
async function act(task: () => Promise<void>) {
  error.value = ''; notice.value = ''; busy.value = true
  try { await task() } catch (cause: any) { error.value = cause?.data?.detail || cause?.statusMessage || cause.message || '操作失败，请重试' }
  finally { busy.value = false }
}
async function create() {
  await act(async () => {
    const library = await api<Library>('/api/knowledge/libraries', { method: 'POST', body: { name: name.value, source_scope: 'personal', idempotency_key: crypto.randomUUID() } })
    selected.value = library.knowledge_base_id; name.value = ''; await load()
  })
}
async function upload(event: Event, document?: Document) {
  const input = event.target as HTMLInputElement, file = input.files?.[0]
  if (!file || !selected.value) return
  await act(async () => {
    const form = new FormData(); form.append('file', file); form.append('idempotency_key', crypto.randomUUID())
    if (document) { form.append('document_id', document.document_id); form.append('expected_version', String(document.active_version)) }
    const result = await api<{ job_id: string, document_id: string }>(`/api/knowledge/libraries/${selected.value}/documents`, { method: 'POST', body: form })
    notice.value = '文件已受理，正在处理。处理完成前将继续使用旧版本。'
    for (let n = 0; n < 120; n++) {
      const job = await api<{ status: string, result?: { status: string } }>(`/api/jobs/${result.job_id}`)
      if (job.status === 'succeeded') {
        if (job.result?.status === 'needs_review') { notice.value = '解析需要复核，候选尚未发布，旧版本继续可用。'; await history({ document_id: result.document_id } as any); await load(); break }
        if (job.result?.status !== 'active') throw new Error('版本未激活，请刷新后检查版本状态')
        notice.value = '文件已可用于问答。'; await load(); break
      }
      if (['failed', 'cancelled'].includes(job.status)) throw new Error('文件处理失败，旧版本仍可使用。请检查文件后重试。')
      await new Promise(resolve => setTimeout(resolve, 1500))
      if (n === 119) notice.value = '文件仍在处理中，可稍后刷新；尚未标记为可用。'
    }
  }); input.value = ''
}
async function ask() {
  await act(async () => {
    answer.value = ''; citations.value = []
    const result = await api<any>('/api/knowledge/chat', { method: 'POST', body: { query: query.value, session_id: session, source_selection: { mode: 'personal_only', personal_knowledge_base_ids: [selected.value] } } })
    answer.value = result.answer || result.message; citations.value = result.citations || []
  })
}
async function remove(document: Document) {
  await act(async () => { await api(`/api/knowledge/documents/${document.document_id}`, { method: 'DELETE' }); qualityDocument.value = ''; qualityVersion.value = ''; answer.value = ''; citations.value = []; await load(); notice.value = '文件已停止使用，原件与索引正在清理。' })
}
async function history(document: Document) {
  qualityDocument.value = document.document_id; qualityVersion.value = ''; qualityRegions.value = []
  versions.value = (await api<any>(`/api/knowledge/documents/${document.document_id}/versions`)).items
}
function beginRename() { renameValue.value = libraries.value.find(library => library.knowledge_base_id === selected.value)?.name || ''; editingLibrary.value = true }
async function renameLibrary() {
  await act(async () => {
    const library = libraries.value.find(library => library.knowledge_base_id === selected.value)!
    await api(`/api/knowledge/libraries/${selected.value}`, { method: 'PATCH', body: { name: renameValue.value, expected_revision: library.revision } })
    editingLibrary.value = false; await load()
  })
}
async function deleteLibrary() {
  if (!window.confirm('删除这个知识库及全部文件？相关历史回答也将停止使用。')) return
  await act(async () => {
    await api(`/api/knowledge/libraries/${selected.value}`, { method: 'DELETE' })
    selected.value = ''; qualityDocument.value = ''; qualityVersion.value = ''; documents.value = []; answer.value = ''; citations.value = []; versions.value = []; editingLibrary.value = false
    await load(); notice.value = '知识库已停止使用，资料正在清理。'
  })
}
const statusLabel: Record<string, string> = { active: '当前可用', stale: '历史版本', failed: '处理失败', uploaded: '等待处理', parsing: '正在解析', needs_review: '等待质量复核' }
function changeLibrary() { qualityDocument.value = ''; qualityVersion.value = ''; answer.value = ''; citations.value = []; versions.value = []; editingLibrary.value = false; act(load) }
onMounted(() => { session = crypto.randomUUID(); act(load) })
</script>

<template>
  <main class="mx-auto w-full max-w-5xl px-5 py-8 md:px-8">
    <header class="mb-7 border-b border-default pb-5">
      <h1 class="text-2xl font-semibold tracking-tight text-highlighted">我的知识库</h1>
      <p class="mt-2 max-w-2xl text-sm text-muted">资料仅对你可见。这里的问答只检索选中的个人知识库，不会自动共享到企业库。</p>
    </header>
    <p v-if="error" role="alert" class="mb-5 rounded-lg border border-error/30 p-3 text-sm text-error">{{ error }}</p>
    <p v-if="notice" role="status" class="mb-5 text-sm text-muted">{{ notice }}</p>
    <form class="mb-6 flex flex-wrap items-end gap-3" @submit.prevent="create">
      <label class="flex min-w-48 flex-1 flex-col gap-2 text-sm">知识库名称<UInput v-model="name" placeholder="例如：金融研究资料" :disabled="busy" /></label>
      <UButton type="submit" :disabled="busy || !name.trim()" icon="i-lucide-plus">新建知识库</UButton>
    </form>
    <div v-if="libraries.length" class="space-y-6">
      <div class="flex flex-wrap items-end justify-between gap-4">
        <label class="flex min-w-48 flex-col gap-2 text-sm">当前知识库<USelect v-model="selected" :items="libraries.map(library => ({ label: library.name, value: library.knowledge_base_id }))" :disabled="busy" @update:model-value="changeLibrary" /></label>
        <div class="flex flex-wrap gap-2"><UButton variant="ghost" color="neutral" :disabled="busy" @click="beginRename">重命名</UButton><UButton variant="ghost" color="error" :disabled="busy" @click="deleteLibrary">删除知识库</UButton></div>
        <label class="inline-flex cursor-pointer items-center gap-2 rounded-lg border border-default px-4 py-2 text-sm focus-within:ring-2 focus-within:ring-primary"><UIcon name="i-lucide-upload" />上传文件<input aria-label="上传文件" type="file" class="sr-only" accept=".pdf,.docx,.xlsx,.md,.csv,.txt,.png,.jpg,.jpeg,.webp" :disabled="busy" @change="upload($event)" /></label>
      </div>
      <form v-if="editingLibrary" class="flex flex-wrap items-end gap-3" @submit.prevent="renameLibrary"><label class="flex flex-1 flex-col gap-2 text-sm">新名称<UInput v-model="renameValue" :disabled="busy" /></label><UButton type="submit" :disabled="busy || !renameValue.trim()">保存名称</UButton><UButton variant="ghost" color="neutral" :disabled="busy" @click="editingLibrary = false">取消</UButton></form>
      <section aria-label="知识库文件" class="divide-y divide-default border-y border-default">
        <p v-if="!documents.length" class="py-10 text-sm text-muted">还没有资料。上传 PDF、Word、Excel 或 Markdown，处理完成后即可提问。</p>
        <div v-for="document in documents" :key="document.document_id" class="flex flex-wrap items-center justify-between gap-3 py-4">
          <div class="min-w-0 flex-1"><h2 class="break-words text-sm font-medium">{{ document.title }}</h2><p class="mt-1 text-xs text-muted">{{ document.active_version ? `当前版本 ${document.active_version}` : '等待处理完成' }}</p></div>
          <div class="flex flex-wrap gap-2"><UButton variant="ghost" color="neutral" :disabled="busy" @click="history(document)">版本</UButton><label class="cursor-pointer rounded-lg border border-default px-3 py-2 text-xs focus-within:ring-2 focus-within:ring-primary">上传新版本<input type="file" :aria-label="`替换 ${document.title}`" class="sr-only" accept=".pdf,.docx,.xlsx,.md,.csv,.txt,.png,.jpg,.jpeg,.webp" :disabled="busy || !document.active_version" @change="upload($event, document)" /></label><UButton variant="ghost" color="error" :disabled="busy" @click="remove(document)">删除</UButton></div>
        </div>
      </section>
      <section v-if="versions.length" aria-label="版本记录" class="text-sm"><h2 class="mb-3 font-medium">版本记录</h2><p v-for="version in versions" :key="version.document_version_id" class="mb-2 flex flex-wrap items-center gap-3 break-words text-muted">版本 {{ version.version }} · {{ statusLabel[version.status] || '正在处理' }}<UButton size="xs" variant="ghost" @click="qualityVersion = version.document_version_id; qualityRegions = []">查看解析质量</UButton></p></section>
      <ParseQuality v-if="qualityDocument && qualityVersion" :document-id="qualityDocument" :version-id="qualityVersion" :regions="qualityRegions" /><form class="border-t border-default pt-6" @submit.prevent="ask">
        <label class="mb-3 block font-medium" for="personal-question">仅使用这个知识库提问</label><UTextarea id="personal-question" v-model="query" class="w-full" placeholder="Ask a question in English…" :rows="3" :disabled="busy" />
        <div class="mt-3 flex items-center justify-between gap-3"><span class="text-xs text-muted">不会补用企业资料；证据不足时会明确说明。</span><UButton type="submit" :loading="busy" :disabled="busy || !query.trim()" icon="i-lucide-arrow-up">提问</UButton></div>
      </form>
      <section v-if="answer" aria-label="问答结果" class="max-w-3xl border-t border-default pt-6"><p class="whitespace-pre-wrap text-sm leading-7">{{ answer }}</p><ol class="mt-5 space-y-3 text-sm"><li v-for="(citation, index) in citations" :key="citation.evidence_id || index"><a class="text-primary underline underline-offset-4" :href="citation.source_url" target="_blank" rel="noopener">[{{ index + 1 }}] {{ citation.title }} · 版本 {{ citation.source?.version }}</a><UButton v-if="citation.source_regions?.length" size="xs" variant="ghost" @click="qualityDocument = citation.doc_id; qualityVersion = citation.source.document_version_id; qualityRegions = citation.source_regions">查看引用位置</UButton><p class="mt-1 line-clamp-4 whitespace-pre-wrap text-xs leading-5 text-muted">{{ citation.snippet }}</p></li></ol></section>
    </div>
    <p v-else-if="!busy" class="py-8 text-sm text-muted">先创建一个个人知识库，再上传你的资料。</p>
  </main>
</template>
