<script setup lang="ts">
import { ref, onMounted, onUnmounted } from 'vue'
import { useRoute } from 'vue-router'
import { $fetch } from 'ofetch'
import { useCsrf } from '../composables/useCsrf'
const route = useRoute(), ready = ref(false), error = ref('')
const { csrf, headerName } = useCsrf()
const did = String(route.query.document || ''), vid = String(route.query.version || ''), chunk = String(route.query.chunk || '')
async function verify() {
  ready.value = false; error.value = ''
  try {
    if (!/^[a-zA-Z0-9_-]+$/.test(did) || !/^[a-zA-Z0-9_-]+$/.test(vid)) throw new Error('invalid')
    await $fetch(`/api/knowledge/documents/${did}`)
    if (route.query.artifact) await $fetch('/api/knowledge/artifacts/check', { method: 'POST', headers: { [headerName]: csrf() }, body: { artifact_ids: [String(route.query.artifact)] } })
    ready.value = true
  } catch { error.value = '来源已更新、删除或不再可访问。' }
}
onMounted(() => { verify(); window.addEventListener('focus', verify) })
onUnmounted(() => window.removeEventListener('focus', verify))
</script>
<template><main class="mx-auto max-w-5xl px-5 py-8"><h1 class="text-2xl font-semibold text-highlighted">原文定位</h1><p v-if="error" role="alert" class="mt-5 text-error">{{ error }}</p><ParseQuality v-if="ready" :document-id="did" :version-id="vid" :chunk-id="chunk" read-only /><MultimodalEvidence v-if="ready" :document-id="did" :version-id="vid" /></main></template>
