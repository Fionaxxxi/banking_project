<script setup lang="ts">
import { ref, onMounted, onUnmounted } from 'vue'
import { $fetch } from 'ofetch'
import { useCsrf } from '../composables/useCsrf'
const { csrf, headerName } = useCsrf()
const api = $fetch.create({onRequest({options}) { const h=new Headers(options.headers);h.set(headerName,csrf());options.headers=h }})
const libraries=ref<any[]>([]), selected=ref(''), query=ref(''), hits=ref<any[]>([]), build=ref<any>(null)
const error=ref(''), notice=ref(''), busy=ref(false), consent=ref(false), reason=ref(''), generation=ref(0)
function selection() { const scope=libraries.value.find(k=>k.knowledge_base_id===selected.value)?.source_scope;return scope==='personal'?{mode:'personal_only',personal_knowledge_base_ids:[selected.value]}:{mode:'enterprise_only',enterprise_knowledge_base_ids:[selected.value]} }
async function act(task:()=>Promise<void>) {error.value='';notice.value='';busy.value=true;try{await task()}catch(e:any){error.value=e?.data?.code==='wiki_source_count_budget'?'当前构建支持 1–8 份文件，请选择较小的知识库。':e?.status===409?'来源或版本状态已变化，请刷新后重试。':'操作未完成，请检查权限与服务状态后重试。'}finally{busy.value=false}}
async function search() { await act(async()=>{hits.value=[];const r=await api<any>('/api/wiki/online/search',{method:'POST',body:{query:query.value,source_selection:selection()}});hits.value=r.items;notice.value=hits.value.length?'Wiki 用于导航；回答请核验原文。':'暂无可用 Wiki，请使用原文问答。'}) }
async function createBuild() { await act(async()=>{const r=await api<any>('/api/wiki/builds',{method:'POST',body:{knowledge_base_id:selected.value,idempotency_key:crypto.randomUUID(),remote_processing_allowed:consent.value}});build.value={...r};notice.value='已受理。请刷新构建状态，完成后逐条核验原文。'}) }
async function refresh() { const id=build.value.build_id;build.value=null;await act(async()=>{build.value=await api<any>(`/api/wiki/builds/${id}`);generation.value=build.value.publication_generation}) }
async function review(decision:string) { await act(async()=>{await api(`/api/wiki/builds/${build.value.build_id}/review`,{method:'POST',body:{decision,expected_input_hash:build.value.input_hash,reason:reason.value}});notice.value='审核已记录。';build.value=await api(`/api/wiki/builds/${build.value.build_id}`)}) }
async function publish() { await act(async()=>{await api(`/api/wiki/builds/${build.value.build_id}/publish`,{method:'POST',body:{expected_generation:generation.value}});notice.value='已发布。';build.value=await api(`/api/wiki/builds/${build.value.build_id}`)}) }
async function reload(){hits.value=[];build.value=null;await act(async()=>{libraries.value=(await api<any>('/api/knowledge/libraries')).items.filter((k:any)=>k.source_scope!=='attachment');if(!libraries.value.some(k=>k.knowledge_base_id===selected.value))selected.value=libraries.value[0]?.knowledge_base_id||''})}
onMounted(()=>{reload();window.addEventListener('focus',reload)})
onUnmounted(()=>window.removeEventListener('focus',reload))
</script>

<template>
  <main class="mx-auto max-w-4xl space-y-6 px-5 py-8">
    <header><h1 class="text-2xl font-semibold">Wiki 导航</h1><p class="mt-2 text-muted">按知识库浏览已发布的概念与实体，沿引用回到原始文档。</p></header>
    <p v-if="error" role="alert" class="text-error break-words">{{ error }}</p><p v-if="notice" role="status" class="text-muted">{{ notice }}</p>
    <form class="flex flex-wrap items-end gap-3" @submit.prevent="search">
      <label class="flex min-w-0 flex-1 flex-col gap-2">知识库<select v-model="selected" aria-label="知识库" class="rounded border border-default bg-default p-2" @change="hits=[];build=null"><option value="" disabled>请选择</option><option v-for="k in libraries" :key="k.knowledge_base_id" :value="k.knowledge_base_id">{{ k.source_scope==='personal'?'个人':'企业' }} · {{ k.name }}</option></select></label>
      <label class="flex min-w-0 flex-1 flex-col gap-2">概念或别名<UInput v-model="query" placeholder="例如 Liquidity" /></label>
      <UButton type="submit" :disabled="busy||!selected||!query.trim()" :loading="busy">查找</UButton>
    </form>
    <section aria-label="Wiki 搜索结果" class="divide-y divide-default">
      <article v-for="p in hits" :key="p.page_id" class="space-y-3 py-5"><h2 class="text-lg font-semibold">{{ p.title }}</h2><p class="text-sm text-muted">{{ p.scope==='personal'?'仅本人':'企业' }} · {{ p.aliases?.join(' / ') }} · {{ p.revision_id }}</p><p v-for="c in p.claims" :key="c.claim_id" class="leading-relaxed">{{ c.text }}</p><div class="flex flex-wrap gap-3"><RouterLink v-for="s in p.source_dependencies" :key="s.document_version_id" :to="{path:'/source-viewer',query:{document:s.document_id,version:s.document_version_id}}" class="text-primary underline">查看原文 · 版本 {{ s.version }}</RouterLink></div></article>
    </section>
    <details class="border-t border-default pt-4"><summary class="cursor-pointer font-medium">构建与审核</summary><div class="mt-4 space-y-4">
      <p class="text-sm text-muted">构建会把当前库的授权内容交给已配置的模型。个人库保持独立，审核发布后才进入导航。</p>
      <label class="flex gap-2"><input v-model="consent" type="checkbox">同意此次远程处理</label><UButton :disabled="busy||!selected||!consent" @click="createBuild">构建 Wiki</UButton>
      <div v-if="build" class="space-y-3"><p class="break-all">构建 {{ build.build_id }} · {{ build.status || '排队中' }}</p><UButton variant="outline" :disabled="busy" @click="refresh">刷新构建状态</UButton>
        <article v-for="p in build.result?.pages || []" :key="p.page_id" class="border-b border-default py-3"><h3 class="font-medium">{{ p.title }}</h3><p v-for="c in p.claims" :key="c.claim_id" class="mt-2">{{ c.text }}</p><RouterLink v-for="s in p.source_dependencies" :key="s.document_version_id" :to="{path:'/source-viewer',query:{document:s.document_id,version:s.document_version_id}}" class="mr-3 text-primary underline">核验原文</RouterLink></article>
        <template v-if="build.status==='reviewing'"><label class="flex flex-col gap-2">审核理由（至少 12 字）<UTextarea v-model="reason" /></label><div class="flex gap-3"><UButton :disabled="busy||reason.trim().length<12" @click="review('approve')">原文核验通过</UButton><UButton variant="outline" :disabled="busy||reason.trim().length<12" @click="review('reject')">退回</UButton></div></template>
        <template v-if="build.status==='reviewing' && build.review?.decision==='approve'"><label class="flex flex-col gap-2">预期发布代次（首次为 0）<input v-model.number="generation" type="number" min="0" class="rounded border border-default p-2"></label><UButton :disabled="busy" @click="publish">发布此版本</UButton></template>
      </div>
    </div></details>
  </main>
</template>
