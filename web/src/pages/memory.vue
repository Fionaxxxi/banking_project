<script setup lang="ts">
import { ref,onMounted,onUnmounted } from 'vue'
import { $fetch } from 'ofetch'
import { useCsrf } from '../composables/useCsrf'
const {csrf,headerName}=useCsrf()
const api=$fetch.create({onRequest({options}){const h=new Headers(options.headers);h.set(headerName,csrf());options.headers=h}})
const items=ref<any[]>([]),content=ref(''),category=ref('preference'),error=ref(''),busy=ref(false)
async function load(){items.value=[];items.value=(await api<any>('/api/memory/items')).items}
async function act(task:()=>Promise<void>){busy.value=true;error.value='';try{await task();await load()}catch(e:any){error.value='操作未完成，记忆可能已失效。请刷新后重试。'}finally{busy.value=false}}
async function propose(){await act(async()=>{await api('/api/memory/items',{method:'POST',body:{session_id:'explicit-profile',category:category.value,content:content.value,ttl_days:30}});content.value=''})}
async function decide(item:any,decision:string){await act(async()=>{await api(`/api/memory/items/${item.item_id}/decision`,{method:'POST',body:{decision,expected_revision:item.revision}})})}
const refresh=()=>act(async()=>{})
onMounted(()=>{refresh();window.addEventListener('focus',refresh)})
onUnmounted(()=>window.removeEventListener('focus',refresh))
</script>
<template>
  <main class="mx-auto max-w-3xl space-y-6 px-5 py-8"><header><h1 class="text-2xl font-semibold">我的记忆</h1><p class="mt-2 text-muted">仅已确认的内容可用于后续上下文。记忆不能作为回答证据；文档事实随原文权限和版本失效。</p></header>
    <p v-if="error" role="alert" class="text-error break-words">{{ error }}</p>
    <form class="space-y-3" @submit.prevent="propose"><label class="flex flex-col gap-2">类型<select v-model="category" class="rounded border border-default bg-default p-2"><option value="preference">个人偏好</option><option value="goal">研究目标</option><option value="user_statement">我的陈述</option></select></label><label class="flex flex-col gap-2">希望记住的内容<UTextarea v-model="content" :maxlength="500" placeholder="例如：回答优先使用英文，并保留原文引用。" /></label><UButton type="submit" :loading="busy" :disabled="busy||!content.trim()">提交待确认记忆</UButton><p class="text-sm text-muted">有效期为 30 天，提交后仍需明确确认。</p></form>
    <section aria-label="记忆列表" class="divide-y divide-default"><p v-if="!items.length" class="py-6 text-muted">暂无有效记忆。添加偏好或目标后，在这里确认。</p><article v-for="item in items" :key="item.item_id" class="space-y-3 py-5"><p class="whitespace-pre-wrap break-words">{{ item.content }}</p><p class="text-sm text-muted">{{ item.status==='confirmed'?'已确认':'待确认' }} · 到期 {{ new Date(item.expires_at_ms).toLocaleDateString() }} · {{ item.sources?.length?'依赖原文':'本人提供' }}</p><div class="flex gap-3"><UButton v-if="item.status==='proposed'" :disabled="busy" @click="decide(item,'confirm')">确认记忆</UButton><UButton variant="outline" :disabled="busy" @click="decide(item,'revoke')">撤销</UButton></div></article></section>
  </main>
</template>
