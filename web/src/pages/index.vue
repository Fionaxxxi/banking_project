<script setup lang="ts">
import { ref, computed } from 'vue'
import { useRouter } from 'vue-router'
import { $fetch } from 'ofetch'
import { useChats } from '../composables/useChats'
import { useCsrf } from '../composables/useCsrf'
import { useUserSession } from '../composables/useUserSession'
import Navbar from '../components/Navbar.vue'
import AnswerModeSwitch from '../components/chat/AnswerModeSwitch.vue'
import RetrievalModeSelect from '../components/chat/RetrievalModeSelect.vue'

const { fetchChats } = useChats()
const { csrf, headerName } = useCsrf()
const { user } = useUserSession()
const input = ref('')
const answerMode = ref<'chat' | 'deep_research'>('chat')
const retrievalMode = ref<'hybrid' | 'vector' | 'bm25'>('hybrid')
const loading = ref(false)
const router = useRouter()


const greeting = computed(() => {
  const hour = new Date().getHours()
  let timeGreeting = '晚上好'
  if (hour < 12) timeGreeting = '早上好'
  else if (hour < 18) timeGreeting = '下午好'

  const name = user.value?.name?.split(' ')[0] || user.value?.username

  return name ? `${timeGreeting}, ${name}` : timeGreeting
})

async function createChat(prompt: string) {
  if (loading.value || !prompt.trim()) return
  input.value = ''
  loading.value = true
  try {
    const chat = await $fetch('/api/chats', {
      method: 'POST',
      headers: { [headerName]: csrf() },
      body: { input: prompt }
    })
    await fetchChats()
    if (chat?.id) {
      router.push({
        path: `/chat/${chat.id}`,
        query: {
          mode: answerMode.value,
          retrieval: retrievalMode.value,
        },
      })
    }
  } catch (e: unknown) {
    const msg = e instanceof Error ? e.message : 'Failed to create chat'
    console.error('createChat error:', msg)
  } finally {
    loading.value = false
  }
}

function onSubmit() {
  const text = input.value
  input.value = ''
  createChat(text)
}

const quickChats = [
  { label: '对比 LCR 与 NSFR 的监管目的', icon: 'i-lucide-scale' },
  { label: '总结最新上传报告的核心风险', icon: 'i-lucide-file-search' },
  { label: '提取财务表格中的关键指标', icon: 'i-lucide-table-2' },
  { label: '基于知识库生成研究提纲', icon: 'i-lucide-list-tree' },
]

const fileInputRef = ref<HTMLInputElement | null>(null)

function triggerFileUpload() {
  fileInputRef.value?.click()
}

function handleFileUpload(event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0]
  if (!file) return
  const reader = new FileReader()
  reader.onload = (e) => {
    const content = e.target?.result as string
    input.value = (input.value ? input.value + '\n\n' : '') + `[Attached: ${file.name}]\n${content.slice(0, 500)}`
  }
  reader.readAsText(file)
}

const plusMenuItems = computed(() => [[
  {
    label: 'Upload File',
    icon: 'i-lucide-paperclip',
    onSelect: () => triggerFileUpload()
  }
]])
</script>

<template>
  <UDashboardPanel
    id="home"
    class="min-h-0"
    :ui="{ body: 'p-0 sm:p-0' }"
  >
    <template #header>
      <Navbar />
    </template>

    <template #body>
      <UContainer class="home-workspace">
        <div class="home-intro">
          <div class="home-mark" aria-hidden="true"><UIcon name="i-lucide-landmark" /></div>
          <h1>{{ greeting }}</h1>
          <p>从企业知识中获得有依据、可追溯的回答。</p>
        </div>

        <UChatPrompt
          v-model="input"
          :status="loading ? 'streaming' : 'ready'"
          class="workspace-composer [view-transition-name:chat-prompt]"
          variant="outline"
          :ui="{ base: 'px-2', footer: 'composer-footer' }"
          :placeholder="answerMode === 'deep_research' ? '描述研究目标、范围和期望产出…' : '询问制度、报告、指标或上传附件…'"
          @submit="onSubmit"
        >
          <template #footer>
            <UDropdownMenu
              :items="plusMenuItems"
              :content="{ align: 'start' }"
            >
              <UButton
                color="neutral"
                variant="ghost"
                size="sm"
                icon="i-lucide-plus"
                class="composer-icon-button"
                aria-label="添加附件"
              />
            </UDropdownMenu>

            <AnswerModeSwitch v-model="answerMode" />

            <div class="ms-auto flex items-center gap-1">
              <RetrievalModeSelect v-model="retrievalMode" />
              <UChatPromptSubmit
                color="primary"
                size="sm"
                class="composer-submit"
              />
            </div>
          </template>
        </UChatPrompt>

        <!-- Hidden file input -->
        <input
          ref="fileInputRef"
          type="file"
          accept=".txt,.md,.pdf,.docx,.json"
          class="hidden"
          @change="handleFileUpload"
        >


        <div class="quick-prompts" aria-label="示例问题">
          <UButton
            v-for="quickChat in quickChats"
            :key="quickChat.label"
            :icon="quickChat.icon"
            :label="quickChat.label"
            size="sm"
            color="neutral"
            variant="ghost"
            class="quick-prompt"
            @click="createChat(quickChat.label)"
          />
        </div>
      </UContainer>
    </template>
  </UDashboardPanel>
</template>
