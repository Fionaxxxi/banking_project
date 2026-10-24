<script setup lang="ts">
import { ref,onMounted } from 'vue'
import { $fetch } from 'ofetch'
import { useCsrf } from '../../../composables/useCsrf'
const props=defineProps<{state:Record<string,any>}>(),emit=defineEmits<{updated:[]}>()
const {csrf,headerName}=useCsrf()
const budget=ref({...props.state.resource_budget}),libraries=ref<any[]>([]),selected=ref<string[]>([...new Set<string>((props.state.knowledge_sources||[]).map((s:any)=>s.knowledge_base_id))]),error=ref(''),busy=ref(false)
const labels={searches:'检索次数',ocr_pages:'OCR 页数',vision_calls:'视觉调用',image_pixels:'图像像素',input_tokens:'输入 Token 预留上限',output_tokens:'输出 Token 上限'}
async function propose(){busy.value=true;error.value='';try{
  const groups:any={enterprise_knowledge_base_ids:[],personal_knowledge_base_ids:[],attachment_ids:[]}
  for(const kid of selected.value){const k=libraries.value.find(k=>k.knowledge_base_id===kid);if(!k)throw Error('请刷新后检查来源');groups[k.source_scope==='enterprise'?'enterprise_knowledge_base_ids':k.source_scope==='personal'?'personal_knowledge_base_ids':'attachment_ids'].push(kid)}
  const scopes=Object.values(groups).filter((ids:any)=>ids.length).length
  const mode=scopes>1?'mixed':groups.personal_knowledge_base_ids.length?'personal_only':groups.attachment_ids.length?'attachment_only':'enterprise_only'
  await $fetch(`/api/research/${props.state.research_id}/scope-proposal`,{method:'POST',headers:{[headerName]:csrf()},body:{source_selection:{mode,...groups},resource_budget:budget.value,expected_version:props.state.plan.version}})
  emit('updated')
}catch(e:any){error.value=e?.statusMessage||e.message||'提交失败'}finally{busy.value=false}}
onMounted(async()=>{try{libraries.value=(await $fetch<any>('/api/knowledge/libraries')).items}catch{error.value='无法读取知识库，请刷新重试'}})
</script>
<template><details class="mt-4"><summary class="cursor-pointer text-sm">提出来源或预算变更</summary><form class="mt-3 space-y-3" @submit.prevent="propose"><p class="text-sm text-muted">变更需另行审批。新增来源获批后，原研究任务会重新执行并重新审查证据。</p><fieldset><legend class="mb-2 text-sm">知识来源（保留已批准来源）</legend><label v-for="k in libraries" :key="k.knowledge_base_id" class="mb-2 flex items-start gap-2 text-sm"><input v-model="selected" type="checkbox" :value="k.knowledge_base_id"><span class="break-words">{{ k.source_scope==='personal'?'个人':'企业' }} · {{ k.name }}</span></label></fieldset><div class="grid grid-cols-1 gap-3 sm:grid-cols-2"><label v-for="(label,key) in labels" :key="key" class="flex flex-col gap-1 text-sm">{{ label }}<input v-model.number="budget[key]" type="number" min="0" required class="min-w-0 rounded border border-default bg-default p-2"></label></div><p v-if="error" role="alert" class="text-error break-words">{{ error }}</p><UButton type="submit" :loading="busy" :disabled="busy||!selected.length">提交变更审批</UButton></form></details></template>
