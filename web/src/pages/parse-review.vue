<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { $fetch } from 'ofetch'
const route = useRoute(), versions = ref<any[]>([]), selected = ref(''), error = ref('')
const documentId = String(route.query.document || '')
onMounted(async () => {
  try {
    if (!/^[a-zA-Z0-9_-]+$/.test(documentId)) throw new Error('invalid')
    const data = await $fetch<any>(`/api/knowledge/documents/${encodeURIComponent(documentId)}/versions`)
    versions.value = data.items
    selected.value = versions.value.find(v => v.status === 'needs_review')?.document_version_id || versions.value[0]?.document_version_id || ''
  } catch { error.value = '文档已删除或无权查看版本。' }
})
</script>
<template>
  <main class="mx-auto h-full max-w-5xl overflow-y-auto px-5 py-8">
    <h1 class="text-2xl font-semibold text-highlighted">版本与解析复核</h1>
    <p class="mt-3 text-sm text-muted">核对原件后记录复核结论。仅文件所有者或企业管理员可批准候选版本。</p>
    <p v-if="error" role="alert" class="mt-5 text-error">{{ error }}</p>
    <label v-if="versions.length" class="my-5 flex flex-wrap items-center gap-3 text-sm">选择版本<select v-model="selected" class="max-w-full rounded border border-default bg-default p-2"><option v-for="v in versions" :key="v.document_version_id" :value="v.document_version_id">版本 {{ v.version }} · {{ v.status === 'needs_review' ? '待复核' : v.status === 'active' ? '当前可用' : '历史／处理中' }}</option></select></label>
    <ParseQuality v-if="selected" :document-id="documentId" :version-id="selected" />
  </main>
</template>
