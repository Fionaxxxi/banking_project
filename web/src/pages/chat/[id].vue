<script setup lang="ts">
import { ref, computed, watch, onMounted } from 'vue'
import { $fetch } from 'ofetch'
import { Chat } from '@ai-sdk/vue'
import { DefaultChatTransport } from 'ai'
import type { UIMessage } from 'ai'
import { useModels } from '../../composables/useModels'
import { useChats } from '../../composables/useChats'
import { useCsrf } from '../../composables/useCsrf'
import { uploadKnowledgeDocument } from '../../composables/uploadKnowledgeDocument'
import { useFavorites } from '../../composables/useFavorites'
import { useRoute, useRouter } from 'vue-router'
import ChatMessageContent from '../../components/chat/message/MessageContent.vue'
import ChatMessageActions from '../../components/chat/message/MessageActions.vue'
import ChatVisibility from '../../components/chat/ChatVisibility.vue'
import ChatTitle from '../../components/chat/ChatTitle.vue'
import ChatIndicator from '../../components/chat/Indicator.vue'
import Navbar from '../../components/Navbar.vue'
import SelectionDrawer from '../../components/chat/SelectionDrawer.vue'
import DialogueTreeModal from '../../components/chat/DialogueTreeModal.vue'
import TopicDocumentPool from '../../components/chat/TopicDocumentPool.vue'
import DocumentModal from '../../components/chat/DocumentModal.vue'
import SoulModal from '../../components/chat/SoulModal.vue'
import SuggestionModal from '../../components/chat/SuggestionModal.vue'
import AnswerModeSwitch from '../../components/chat/AnswerModeSwitch.vue'
import RetrievalModeSelect from '../../components/chat/RetrievalModeSelect.vue'
import type { Vote } from '../../../server/utils/drizzle'

const route = useRoute<'/chat/[id]'>()
const router = useRouter()
const toast = useToast()
const { model } = useModels()
const { fetchChats, chats } = useChats()
const { csrf, headerName } = useCsrf()


const data = await $fetch(`/api/chats/${route.params.id}`).catch((e) => {
  console.error('[chat/[id]] fetch failed:', e)
  return null
})

const isOwner = computed(() => data?.isOwner ?? false)
const visibility = ref<'public' | 'private'>(data?.visibility ?? 'private')
const title = ref<string | null>(data?.title ?? null)

// Topic Space State
const topic = ref<any>(null)
if (data?.topicId) {
  $fetch(`/api/topics/${data.topicId}`).then((t) => {
    topic.value = t
  }).catch(() => {})
}

watch(() => chats.value.find(c => c.id === data?.id)?.label, (label) => {
  if (label && label !== 'Untitled') {
    title.value = label
  }
})

const votes = ref<Vote[]>([])
if (isOwner.value) {
  $fetch(`/api/chats/votes/${route.params.id}`).then((v) => {
    votes.value = v
  }).catch(() => {})
}

const input = ref('')

const greeting = computed(() => {
  const hour = new Date().getHours()
  let timeGreeting = '晚上好'
  if (hour < 12) timeGreeting = '早上好'
  else if (hour < 18) timeGreeting = '下午好'
  return timeGreeting
})

const visibleMessages = computed(() => {
  return chat.messages?.filter(m => m.role === 'user' || m.role === 'assistant') || []
})

const fileInputRef = ref<HTMLInputElement | null>(null)
const deepResearchMode = ref(route.query.mode === 'deep_research')
const answerMode = computed<'chat' | 'deep_research'>({
  get: () => deepResearchMode.value ? 'deep_research' : 'chat',
  set: value => { deepResearchMode.value = value === 'deep_research' },
})
const retrievalMode = ref<'hybrid' | 'vector' | 'bm25'>(
  route.query.retrieval === 'vector' || route.query.retrieval === 'bm25' ? route.query.retrieval : 'hybrid',
)
const uploading = ref(false)
const pendingUploadVisibility = ref<'users' | 'departments' | 'all'>('users')
const agentStage = ref('completed')
const agentDetail = ref('最近一次回答已完成，可展开查看执行链路。')

function triggerFileUpload(visibility: 'users' | 'departments' | 'all' = 'users') {
  pendingUploadVisibility.value = visibility
  fileInputRef.value?.click()
}

async function handleFileUpload(event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0]
  if (!file) return
  if (uploading.value) return
  uploading.value = true
  try {
    toast.add({ title: '正在处理附件', description: '解析与索引完成后即可提问。', color: 'info' })
    const uploaded = await uploadKnowledgeDocument(file, pendingUploadVisibility.value, { [headerName]: csrf() })
    attachmentIds.value.push(uploaded.attachment_id)
    sessionStorage.setItem(`attachments:${data?.id}`, JSON.stringify(attachmentIds.value))
    input.value = (input.value ? input.value + '\n\n' : '') + `[Source: ${uploaded.title}]\n`
    toast.add({ title: '附件已完成解析与索引', description: `${uploaded.chunk_count} 个知识分块`, color: 'success' })
  } catch (error: any) {
    toast.add({ title: '附件上传失败', description: error?.message || '请检查文件格式与权限', color: 'error' })
  } finally {
    uploading.value = false
    ;(event.target as HTMLInputElement).value = ''
  }
}

const plusMenuItems = computed(() => [[
  {
    label: '上传附件（仅自己）',
    icon: 'i-lucide-paperclip',
    onSelect: () => triggerFileUpload('users')
  },
  {
    label: '上传附件（本部门）',
    icon: 'i-lucide-users',
    onSelect: () => triggerFileUpload('departments')
  },
  {
    label: '上传附件（全员）',
    icon: 'i-lucide-building-2',
    onSelect: () => triggerFileUpload('all')
  }
]])


const attachmentIds = ref<string[]>(JSON.parse(sessionStorage.getItem(`attachments:${data?.id}`) || '[]'))
type SavedSource = { source_scope: string, document_id: string, knowledge_base_id: string }
const savedSources: SavedSource[] = ((data?.messages || []) as UIMessage[]).filter(message => message.role === 'assistant').flatMap(message => (message.parts as { type: string, data?: { sources?: SavedSource[] } }[] || []).filter(part => part.type === 'data-source-proof').flatMap(part => part.data?.sources || []))
const selectedSources = () => {
  const attachment = [...new Set([...attachmentIds.value, ...savedSources.filter(source => source.source_scope === 'attachment').map(source => source.document_id)])]
  const personal = [...new Set(savedSources.filter(source => source.source_scope === 'personal').map(source => source.knowledge_base_id))]
  if (!attachment.length && !personal.length) return undefined
  const enterprise = [...new Set(savedSources.filter(source => source.source_scope === 'enterprise').map(source => source.knowledge_base_id))]
  const scopes = [enterprise, personal, attachment].filter(ids => ids.length).length
  return { mode: scopes > 1 ? 'mixed' : personal.length ? 'personal_only' : 'attachment_only', enterprise_knowledge_base_ids: enterprise, personal_knowledge_base_ids: personal, attachment_ids: attachment }
}

const chat = new Chat({
  id: data?.id,
  messages: data?.messages,
  transport: new DefaultChatTransport({
    api: `/api/chats/${data?.id}`,
    headers: { [headerName]: csrf() },
    body: () => ({ model: model.value, mode: answerMode.value, retrieval_mode: retrievalMode.value, source_selection: selectedSources() }),
  }),
  onData: (dataPart) => {
    if (dataPart.type === 'data-agent-stage') {
      const payload = (dataPart as any).data || {}
      agentStage.value = payload.stage || agentStage.value
      agentDetail.value = payload.detail || ''
    }
    if (dataPart.type === 'data-chat-title') {
      fetchChats()
    }
  },
  onError(error) {
    let message = error.message
    if (typeof message === 'string' && message[0] === '{') {
      try {
        message = JSON.parse(message).message || message
      } catch {
        // keep original message on malformed JSON
      }
    }
    toast.add({
      description: message,
      icon: 'i-lucide-alert-circle',
      color: 'error',
      duration: 0,
    })
  },
})

function handleSubmit(e: Event) {
  e.preventDefault()
  if (uploading.value) return
  if (input.value.trim()) {
    agentStage.value = 'understanding'
    agentDetail.value = '正在识别问题意图、模式与可用知识范围。'
    chat.sendMessage({ text: input.value }, { body: { model: model.value, mode: answerMode.value, retrieval_mode: retrievalMode.value, source_selection: selectedSources() } })
    input.value = ''
  }
}

const editingMessageId = ref<string | null>(null)

function startEdit(message: UIMessage) {
  if (editingMessageId.value) return
  editingMessageId.value = message.id
}

function cancelEdit() {
  editingMessageId.value = null
}

async function saveEdit(message: UIMessage, text: string) {
  try {
    await $fetch(`/api/chats/messages/${data!.id}`, {
      method: 'DELETE',
      headers: { [headerName]: csrf() },
      body: { messageId: message.id, type: 'edit' },
    })
  } catch {
    toast.add({
      description: 'Failed to update message',
      icon: 'i-lucide-alert-circle',
      color: 'error',
    })
    return
  }

  editingMessageId.value = null
  chat.sendMessage({ text, messageId: message.id })
}

async function regenerateMessage(message: UIMessage) {
  try {
    await $fetch(`/api/chats/messages/${data!.id}`, {
      method: 'DELETE',
      headers: { [headerName]: csrf() },
      body: { messageId: message.id, type: 'regenerate' },
    })
  } catch {
    toast.add({
      description: 'Failed to regenerate message',
      icon: 'i-lucide-alert-circle',
      color: 'error',
    })
    return
  }

  chat.regenerate({ messageId: message.id })
}

function getVote(messageId: string) {
  const vote = votes.value.find(v => v.messageId === messageId)
  if (!vote) return null
  return !!vote.isUpvoted
}

async function vote(message: UIMessage, isUpvoted: boolean) {
  const snapshot = votes.value.map(v => ({ ...v }))
  const toggling = getVote(message.id) === isUpvoted
  const next = toggling ? null : isUpvoted

  votes.value = next === null
    ? votes.value.filter(v => v.messageId !== message.id)
    : [
        ...votes.value.filter(v => v.messageId !== message.id),
        { chatId: data!.id, messageId: message.id, isUpvoted: next },
      ]

  // Prompt user for improvement input when thumbs down is clicked
  if (next === false) {
    suggestMessageId.value = message.id
    showSuggestionModal.value = true
  }


  try {
    await $fetch(`/api/chats/votes/${data!.id}`, {
      method: 'POST',
      headers: { [headerName]: csrf() },
      body: next === null ? { messageId: message.id } : { messageId: message.id, isUpvoted: next },
    })
  } catch {
    votes.value = snapshot
    toast.add({
      description: 'Failed to save vote',
      icon: 'i-lucide-alert-circle',
      color: 'error',
    })
  }
}

// === Topic & Branch Features ===
const showSelectionDrawer = ref(false)
const selectedText = ref('')
const selectedContextText = ref('')
const floatAskPos = ref<{ x: number; y: number } | null>(null)

const showDialogueTree = ref(false)
const showDocumentPool = ref(false)
const showDocumentModal = ref(false)
const previewDocId = ref('')
const showSoulModal = ref(false)

const showSuggestionModal = ref(false)
const suggestMessageId = ref('')

function handleTextSelection() {
  setTimeout(() => {
    const selection = window.getSelection()
    const text = selection?.toString().trim()
    if (text && text.length > 1) {
      selectedText.value = text
      
      // Traverse up DOM to extract full parent message text
      let fullMessageText = ''
      let node: Node | null = selection?.anchorNode || null
      while (node && node !== document.body) {
        if (node instanceof HTMLElement) {
          if (
            node.classList.contains('chat-message-content') ||
            node.getAttribute('data-role') ||
            node.querySelector('.whitespace-pre-wrap') ||
            node.querySelector('.chat-comark')
          ) {
            fullMessageText = node.innerText
            break
          }
        }
        node = node.parentNode
      }

      if (!fullMessageText && selection?.anchorNode?.parentElement) {
        let parent: HTMLElement | null = selection.anchorNode.parentElement
        while (parent && parent !== document.body && parent.innerText.length < 10000) {
          if (parent.tagName === 'DIV' || parent.tagName === 'ARTICLE' || parent.tagName === 'SECTION') {
            fullMessageText = parent.innerText
            break
          }
          parent = parent.parentElement
        }
      }

      selectedContextText.value = (fullMessageText || selection?.anchorNode?.parentElement?.innerText || text).trim()

      const range = selection?.getRangeAt(0)
      const rect = range?.getBoundingClientRect()
      if (rect && rect.width > 0) {
        floatAskPos.value = {
          x: rect.left + rect.width / 2,
          y: rect.top - 10
        }
      }
    } else {
      floatAskPos.value = null
    }
  }, 20)
}

function copySelectedText() {
  if (selectedText.value) {
    navigator.clipboard.writeText(selectedText.value)
    floatAskPos.value = null
    window.getSelection()?.removeAllRanges()
    toast.add({ title: '已复制划选文本', color: 'success' })
  }
}

function openSelectionDrawer() {
  showSelectionDrawer.value = true
  floatAskPos.value = null
  window.getSelection()?.removeAllRanges()
}



async function handleSaveSoul(newSoul: string) {
  if (!topic.value?.id) return
  try {
    const updated: any = await $fetch(`/api/topics/${topic.value.id}`, {
      method: 'PATCH',
      headers: { [headerName]: csrf() },
      body: { soulContent: newSoul }
    })
    topic.value = updated
    toast.add({ title: 'Soul.md 认知记忆修正成功', color: 'success' })
  } catch (err: any) {
    toast.add({ description: err.message, color: 'error' })
  }
}

const { notifyFavoriteChanged } = useFavorites()

async function handleFavoriteMessage(message: UIMessage, isFav: boolean) {
  try {
    await $fetch(`/api/messages/${message.id}/feedback`, {
      method: 'POST',
      headers: { [headerName]: csrf() },
      body: { isFavorite: isFav }
    })
    if (isFav) {
      toast.add({ title: 'Saved to Favorites', color: 'success' })
    }
    // Notify layout sidebar to refresh favorites list immediately
    notifyFavoriteChanged()
  } catch (e) {
    console.error('Favorite error:', e)
  }
}


function openSuggestModal(message: UIMessage) {
  suggestMessageId.value = message.id
  showSuggestionModal.value = true
}

function handlePreviewDoc(docId: string) {
  previewDocId.value = docId
  showDocumentPool.value = false
  showDocumentModal.value = true
}

function handleSelectChatFromTree(chatId: string) {
  showDialogueTree.value = false
  if (chatId !== data?.id) {
    router.push(`/chat/${chatId}`)
  }
}

function handleGlobalMouseDown(e: MouseEvent) {
  const target = e.target as HTMLElement
  // Don't dismiss if clicking inside the pill
  if (target && target.closest('.float-selection-pill')) return
  // Don't dismiss if there is still a selection (e.g. mousedown on selected text itself)
  const text = window.getSelection()?.toString().trim()
  if (text && text.length > 1) return

  floatAskPos.value = null
}

onMounted(() => {
  document.addEventListener('mousedown', handleGlobalMouseDown)

  if (isOwner.value && data?.messages?.length === 1 && data.messages[0]?.role === 'user') {
    chat.regenerate()
  }
})
</script>

<template>
  <UDashboardPanel
    v-if="data?.id"
    id="chat"
    class="relative min-h-0"
    :ui="{ body: 'p-0 sm:p-0 overscroll-none' }"
    @mouseup="handleTextSelection"
  >
    <template #header>
      <div class="flex flex-col w-full">
      <Navbar :agent-mode="answerMode" :agent-stage="agentStage" :agent-detail="agentDetail">
          <template #title>
            <ChatTitle
              :chat-id="data!.id"
              :title="title"
              :is-owner="isOwner"
              @update:title="title = $event"
            />
          </template>

          <ChatVisibility
            v-if="isOwner"
            :chat-id="data!.id"
            :visibility="visibility"
            @update:visibility="visibility = $event"
          />
        </Navbar>
      </div>
    </template>

    <template #body>
      <div class="flex-1 flex flex-row min-h-0 relative overflow-hidden w-full h-full">
        <!-- Main Chat Area (Left Panel) -->
        <div class="flex-1 flex flex-col min-w-0 h-full overflow-y-auto relative">
          <!-- Empty Chat / Branch New Chat Landing View -->
          <UContainer
            v-if="!visibleMessages.length"
            class="home-workspace min-h-[75vh]"
          >
            <div class="home-intro">
              <div class="home-mark" aria-hidden="true"><UIcon name="i-lucide-landmark" /></div>
              <h1>{{ greeting }}</h1>
              <p>继续提问，或切换 Deep Research 完成复杂研究。</p>
            </div>

            <UChatPrompt
              v-if="isOwner"
              v-model="input"
              :error="chat.error"
              :status="chat.status === 'streaming' ? 'streaming' : 'ready'"
              :placeholder="answerMode === 'deep_research' ? '描述研究目标、范围和期望产出…' : '询问制度、报告、指标或上传附件…'"
              variant="outline"
              class="workspace-composer"
              :ui="{ base: 'px-2', footer: 'composer-footer' }"
              @submit="handleSubmit"
            >
              <template #footer>
                <!-- + Menu: Upload File / Deep Research -->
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
                    :status="chat.status === 'streaming' ? 'streaming' : 'ready'"
                    color="primary"
                    size="sm"
                    class="composer-submit"
                    @stop="chat.stop()"
                    @reload="chat.regenerate()"
                  />
                </div>
              </template>
            </UChatPrompt>

          </UContainer>

          <!-- Active Chat Messages View -->
          <UContainer
            v-else
            class="flex-1 flex flex-col gap-4 sm:gap-6 relative"
            @mouseup="handleTextSelection"
          >
            <UChatMessages
              should-auto-scroll
              :messages="chat.messages"
              :status="chat.status"
              :spacing-offset="isOwner ? 160 : 0"
              class="pt-(--ui-header-height) pb-4 sm:pb-6"
            >
              <template #indicator>
                <div class="flex items-center gap-1.5">
                  <ChatIndicator />
                  <UChatShimmer
                    text="正在分析…"
                    class="text-sm"
                  />
                </div>
              </template>

              <template #content="{ message }">
                <div :class="message.role === 'assistant' ? 'assistant-glass' : 'user-message-surface'">
                  <ChatMessageContent
                    :message="message"
                    :editing="isOwner && editingMessageId === message.id"
                    @save="saveEdit"
                    @cancel-edit="cancelEdit"
                  />
                </div>
              </template>

              <template
                v-if="isOwner"
                #actions="{ message }"
              >
                <ChatMessageActions
                  :message="{ ...message, isFavorite: (message as any).isFavorite ?? false }"
                  :streaming="chat.status === 'streaming' && message.id === chat.messages[chat.messages.length - 1]?.id"
                  :editing="editingMessageId === message.id"
                  :vote="getVote(message.id)"
                  @edit="startEdit"
                  @regenerate="regenerateMessage"
                  @vote="vote"
                  @favorite="handleFavoriteMessage"
                  @suggest="openSuggestModal"
                />
              </template>
            </UChatMessages>

            <!-- Sleek Floating Selection Tooltip -->
            <div
              v-if="floatAskPos && selectedText"
              class="float-selection-pill fixed z-50 -translate-x-1/2 -translate-y-full mb-2.5 flex items-center gap-1 p-1 rounded-full bg-zinc-900/90 dark:bg-zinc-800/90 text-white shadow-2xl backdrop-blur-md border border-zinc-700/60 select-none animate-in fade-in zoom-in-95 duration-150 pointer-events-auto"
              :style="{ left: floatAskPos.x + 'px', top: floatAskPos.y + 'px' }"
              @pointerdown.stop
            >
              <button
                type="button"
                class="rounded-full text-zinc-300 hover:text-white hover:bg-zinc-700/60 cursor-pointer px-2.5 py-1 text-xs font-medium flex items-center gap-1.5 transition-colors"
                @pointerdown.stop="copySelectedText"
              >
                <UIcon
                  name="i-lucide-copy"
                  class="w-3.5 h-3.5 text-zinc-400"
                />
                <span>复制</span>
              </button>
              <div class="w-px h-3.5 bg-zinc-700/60" />
              <button
                type="button"
                class="rounded-full text-zinc-200 hover:text-white hover:bg-zinc-700/60 cursor-pointer px-2.5 py-1 text-xs font-medium flex items-center gap-1.5 transition-colors"
                @pointerdown.stop="openSelectionDrawer"
              >
                <UIcon
                  name="i-heroicons-sparkles"
                  class="w-3.5 h-3.5 text-amber-400"
                />
                <span>划词提问</span>
              </button>
            </div>

            <UChatPrompt
              v-if="isOwner"
              v-model="input"
              :error="chat.error"
              :status="chat.status === 'streaming' ? 'streaming' : 'ready'"
              :placeholder="answerMode === 'deep_research' ? '描述研究目标、范围和期望产出…' : '继续追问或引用上文…'"
              variant="outline"
              class="workspace-composer sticky bottom-5 mb-5 [view-transition-name:chat-prompt] z-10"
              :ui="{ base: 'px-2', footer: 'composer-footer' }"
              @submit="handleSubmit"
            >
              <template #footer>
                <!-- + Menu: Upload File / Deep Research -->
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
                    :status="chat.status === 'streaming' ? 'streaming' : 'ready'"
                    color="primary"
                    size="sm"
                    class="composer-submit"
                    @stop="chat.stop()"
                    @reload="chat.regenerate()"
                  />
                </div>
              </template>
            </UChatPrompt>
          </UContainer>
        </div>

        <!-- Shared by both the empty-chat and active-conversation composers. -->
        <input
          ref="fileInputRef"
          type="file"
          accept=".txt,.md,.pdf,.docx,.xlsx,.csv,.json"
          class="hidden"
          @change="handleFileUpload"
        >

        <!-- In-Flow Right Side Panel for Selection Q&A (Same plane layout, non-overlay) -->
        <SelectionDrawer
          v-if="showSelectionDrawer"
          :open="showSelectionDrawer"
          :selected-text="selectedText"
          :context-text="selectedContextText"
          :chat-id="data!.id"
          :topic-id="topic?.id"
          @update:open="showSelectionDrawer = $event"
        />
      </div>
    </template>
  </UDashboardPanel>

  <DialogueTreeModal
    v-if="topic && showDialogueTree"
    :open="showDialogueTree"
    :topic-id="topic.id"
    :current-chat-id="data!.id"
    @update:open="showDialogueTree = $event"
    @select-chat="handleSelectChatFromTree"
  />

  <TopicDocumentPool
    v-if="topic && showDocumentPool"
    :open="showDocumentPool"
    :topic-id="topic.id"
    @update:open="showDocumentPool = $event"
    @preview-doc="handlePreviewDoc"
  />

  <DocumentModal
    v-if="showDocumentModal"
    :open="showDocumentModal"
    :doc-id="previewDocId"
    @update:open="showDocumentModal = $event"
    @ask-selected-text="(txt, ctx) => { selectedText = txt; selectedContextText = ctx; showSelectionDrawer = true; showDocumentModal = false; }"
  />

  <SoulModal
    v-if="topic && showSoulModal"
    :open="showSoulModal"
    :topic-id="topic.id"
    :soul-content="topic.soulContent"
    @update:open="showSoulModal = $event"
    @save-soul="handleSaveSoul"
  />

  <SuggestionModal
    v-if="showSuggestionModal"
    :open="showSuggestionModal"
    :message-id="suggestMessageId"
    @update:open="showSuggestionModal = $event"
    @submit="toast.add({ title: '改进建议已成功提交并存入 Soul', color: 'success' })"
  />
</template>
