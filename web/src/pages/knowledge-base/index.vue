<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { $fetch } from 'ofetch'

interface KnowledgeDocument {
  doc_id: string
  title: string
  filename: string
  source_type: string
  source_url: string
  chunk_count: number
  block_count: number
  uploaded_by: string
  is_own_upload: boolean
  visibility: string
  access_reason: string
  can_open_source: boolean
  acl_entries: Array<{ subject_type: string, subject_id: string }>
}

const items = ref<KnowledgeDocument[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = 20
const isAdmin = ref(false)
const loading = ref(false)
const error = ref('')
const query = ref('')
const sourceType = ref('all')
const ownership = ref('all')
const selected = ref<any | null>(null)
const detailLoading = ref(false)
const pageCount = computed(() => Math.max(1, Math.ceil(total.value / pageSize)))

const sourceLabels: Record<string, string> = {
  local: '本地知识库',
  upload: '上传附件',
  confluence: 'Confluence',
  feishu: '飞书知识库'
}
const accessLabels: Record<string, string> = {
  tenant_admin: '管理员可见',
  own_upload: '我上传的',
  user_acl: '指定给我',
  department_acl: '部门共享',
  all_users: '全员可见'
}

async function load(resetPage = false) {
  if (resetPage) page.value = 1
  loading.value = true
  error.value = ''
  try {
    const response: any = await $fetch('/api/documents', {
      query: {
        page: page.value,
        page_size: pageSize,
        q: query.value.trim(),
        source_type: sourceType.value,
        ownership: ownership.value
      }
    })
    items.value = response.items || []
    total.value = response.total || 0
    isAdmin.value = Boolean(response.is_admin)
  } catch (e: any) {
    error.value = e?.data?.detail || e?.message || '知识库加载失败'
  } finally {
    loading.value = false
  }
}

async function openDocument(item: KnowledgeDocument) {
  detailLoading.value = true
  selected.value = { title: item.title, content: '' }
  try {
    selected.value = await $fetch(`/api/documents/${encodeURIComponent(item.doc_id)}`)
  } catch (e: any) {
    selected.value = null
    error.value = e?.data?.detail || e?.message || '文档正文不可用或无权访问'
  } finally {
    detailLoading.value = false
  }
}

function openSource(item: KnowledgeDocument) {
  window.open(`/api/documents/${encodeURIComponent(item.doc_id)}/source`, '_blank', 'noopener,noreferrer')
}

function changePage(next: number) {
  if (next < 1 || next > pageCount.value || next === page.value) return
  page.value = next
  load()
}

onMounted(() => load())
</script>

<template>
  <main class="mx-auto h-full w-full max-w-7xl overflow-y-auto p-6 lg:p-8">
    <header class="mb-6 flex flex-wrap items-end justify-between gap-4 border-b border-default pb-5">
      <div>
        <h1 class="text-2xl font-semibold tracking-tight text-highlighted">知识库</h1>
        <p class="mt-2 text-sm text-muted">
          {{ isAdmin ? '管理员可查看当前租户的全部文档和权限范围。' : '这里只展示你有权访问的文档，并标记你上传的内容。' }}
        </p>
      </div>
      <p class="tabular-nums text-sm text-muted">当前可见 <strong class="font-semibold text-highlighted">{{ total }}</strong> 篇</p>
    </header>

    <section class="mb-5 grid gap-3 border-b border-default pb-5 md:grid-cols-[1fr_180px_160px_auto]">
      <UInput v-model="query" icon="i-lucide-search" placeholder="搜索标题、文件名或文档 ID" @keyup.enter="load(true)" />
      <USelect v-model="sourceType" :items="[{label:'全部来源',value:'all'},{label:'本地知识库',value:'local'},{label:'上传附件',value:'upload'},{label:'Confluence',value:'confluence'},{label:'飞书知识库',value:'feishu'}]" />
      <USelect v-model="ownership" :items="[{label:'全部可见',value:'all'},{label:'我上传的',value:'mine'}]" />
      <UButton icon="i-lucide-list-filter" :loading="loading" @click="load(true)">筛选</UButton>
    </section>

    <div v-if="error" class="mb-4 rounded-xl border border-error/30 bg-error/10 p-3 text-sm text-error">{{ error }}</div>
    <div v-if="loading && !items.length" class="flex justify-center py-20"><UIcon name="i-lucide-loader-circle" class="size-7 animate-spin text-primary" /></div>
    <div v-else-if="!items.length" class="rounded-2xl border border-dashed border-default py-20 text-center text-muted">
      <UIcon name="i-lucide-library" class="mx-auto mb-3 size-9" />
      <p class="font-medium text-highlighted">没有符合条件的文档</p>
      <p class="mt-1 text-sm">请调整筛选条件，或先上传并完成知识库入库。</p>
    </div>
    <div v-else class="grid gap-3">
      <article v-for="item in items" :key="item.doc_id" class="border-b border-default px-1 py-5 transition-colors hover:bg-elevated/35">
        <div class="flex flex-wrap items-start justify-between gap-4">
          <div class="min-w-0 flex-1">
            <div class="flex flex-wrap items-center gap-2">
              <UIcon :name="item.source_type === 'upload' ? 'i-lucide-file-up' : 'i-lucide-file-text'" class="size-5 shrink-0 text-primary" />
              <h2 class="truncate font-semibold text-highlighted">{{ item.title }}</h2>
              <UBadge color="neutral" variant="soft">{{ sourceLabels[item.source_type] || item.source_type }}</UBadge>
              <UBadge v-if="item.is_own_upload" color="primary" variant="soft">我上传的</UBadge>
            </div>
            <p class="mt-2 truncate text-xs text-muted">{{ item.filename || item.doc_id }}</p>
            <div class="mt-3 flex flex-wrap gap-x-5 gap-y-2 text-xs text-muted">
              <span>知识分块 {{ item.chunk_count }}</span><span>结构块 {{ item.block_count }}</span>
              <span>访问来源：{{ accessLabels[item.access_reason] || item.access_reason }}</span>
              <span v-if="isAdmin">可见范围：{{ item.visibility }}</span>
              <span v-if="isAdmin && item.uploaded_by">上传人：{{ item.uploaded_by }}</span>
            </div>
            <div v-if="isAdmin && item.acl_entries.length" class="mt-3 flex flex-wrap gap-1.5">
              <UBadge v-for="entry in item.acl_entries" :key="`${entry.subject_type}-${entry.subject_id}`" color="neutral" variant="outline">
                {{ entry.subject_type }}:{{ entry.subject_id }}
              </UBadge>
            </div>
          </div>
          <div class="flex shrink-0 gap-2">
            <UButton color="neutral" variant="soft" icon="i-lucide-eye" @click="openDocument(item)">查看内容</UButton>
            <UButton v-if="item.can_open_source" color="neutral" variant="outline" icon="i-lucide-external-link" @click="openSource(item)">源文件</UButton>
            <UButton color="neutral" variant="ghost" :to="`/parse-review?document=${encodeURIComponent(item.doc_id)}`">版本与解析</UButton>
          </div>
        </div>
      </article>
    </div>

    <footer v-if="total > pageSize" class="mt-6 flex items-center justify-center gap-3">
      <UButton color="neutral" variant="outline" :disabled="page <= 1" @click="changePage(page - 1)">上一页</UButton>
      <span class="text-sm text-muted">第 {{ page }} / {{ pageCount }} 页</span>
      <UButton color="neutral" variant="outline" :disabled="page >= pageCount" @click="changePage(page + 1)">下一页</UButton>
    </footer>

    <UModal :open="Boolean(selected)" :ui="{ content: 'sm:max-w-5xl' }" @update:open="value => { if (!value) selected = null }">
      <template #content>
        <div class="max-h-[82vh] overflow-y-auto p-6">
          <div class="mb-4 flex items-center justify-between gap-3 border-b border-default pb-3">
            <h2 class="truncate text-lg font-semibold">{{ selected?.title }}</h2>
            <UButton color="neutral" variant="ghost" icon="i-lucide-x" @click="selected = null" />
          </div>
          <div v-if="detailLoading" class="flex justify-center py-16"><UIcon name="i-lucide-loader-circle" class="size-6 animate-spin" /></div>
          <pre v-else class="whitespace-pre-wrap break-words rounded-xl bg-elevated p-4 text-sm leading-7 text-default">{{ selected?.content || '文档没有可展示的正文。' }}</pre>
          <p v-if="selected?.content_truncated" class="mt-3 text-xs text-warning">正文较长，页面仅展示前 200,000 个字符；可打开源文件查看完整内容。</p>
        </div>
      </template>
    </UModal>
  </main>
</template>
