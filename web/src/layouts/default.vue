<script setup lang="ts">
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { $fetch } from 'ofetch'
import type { DropdownMenuItem } from '@nuxt/ui'
import { useChats } from '../composables/useChats'
import { useUserSession } from '../composables/useUserSession'
import { useChatActions } from '../composables/useChatActions'
import { useFavorites } from '../composables/useFavorites'
import { useCsrf } from '../composables/useCsrf'
import ModalSelectTopic from '../components/ModalSelectTopic.vue'

const router = useRouter()
const route = useRoute()
const { loggedIn, openInPopup, fetchSession } = useUserSession()
const { chats, groups, fetchChats } = useChats()
const { renameChat, deleteChat, createTopicForChat, addChatToTopic } = useChatActions()
const { csrf, headerName } = useCsrf()

await fetchSession()
await fetchChats()

const topics = ref<any[]>([])
const pendingApprovalCount = ref(0)
async function loadPendingApprovals() {
  if (!loggedIn.value) { pendingApprovalCount.value = 0; return }
  try { const rows: any[] = await $fetch('/api/research/approvals'); pendingApprovalCount.value = rows.length } catch { pendingApprovalCount.value = 0 }
}
async function loadTopics() {
  try {
    topics.value = await $fetch('/api/topics')
  } catch {
    topics.value = []
  }
}
await loadTopics()

async function handleTopicsChanged(event: Event) {
  await loadTopics()
  await fetchChats()

  const topicId = (event as CustomEvent<{ topicId?: string }>).detail?.topicId
  if (topicId) {
    expandedTopics.value = new Set([...expandedTopics.value, topicId])
  }
}

let approvalTimer: ReturnType<typeof setInterval> | undefined
onMounted(() => { window.addEventListener('bank-agent:topics-changed', handleTopicsChanged); loadPendingApprovals(); approvalTimer = setInterval(loadPendingApprovals, 15000) })
onUnmounted(() => { window.removeEventListener('bank-agent:topics-changed', handleTopicsChanged); if (approvalTimer) clearInterval(approvalTimer) })

const sidebarOpen = ref(false)
const searchOpen = ref(false)
// Track which topics are expanded in the sidebar
const expandedTopics = ref<Set<string>>(new Set())

// Drag and drop state
const draggedChatId = ref<string | null>(null)
const dragOverTopicId = ref<string | null>(null)

// Topic selection modal state
const showSelectTopicModal = ref(false)
const targetChatIdForTopicModal = ref<string | null>(null)

useFavorites()

watch(loggedIn, () => {
  fetchChats()
  loadTopics()
  loadPendingApprovals()
  sidebarOpen.value = false
})

// Auto-expand topic if current route chat belongs to that topic
watch(() => [route.path, chats.value], () => {
  const currentChatId = route.path.match(/^\/chat\/([^/?#]+)/)?.[1]
  if (currentChatId && chats.value.length) {
    const chat = chats.value.find(c => c.id === currentChatId)
    if (chat && (chat as any).topicId) {
      expandedTopics.value.add((chat as any).topicId)
      expandedTopics.value = new Set(expandedTopics.value)
    }
  }
}, { immediate: true, deep: true })

function toggleTopic(topicId: string) {
  if (expandedTopics.value.has(topicId)) {
    expandedTopics.value.delete(topicId)
  } else {
    expandedTopics.value.add(topicId)
  }
  // Force reactivity
  expandedTopics.value = new Set(expandedTopics.value)
}

// Get all chats belonging to a topic (filtered from already-loaded chats)
function getTopicChats(topicId: string) {
  return chats.value.filter(c => (c as any).topicId === topicId)
}

// Non-topic chats (standalone)
const standaloneChats = computed(() =>
  chats.value.filter(c => !(c as any).topicId)
)

async function createChatInTopic(topicId: string) {
  try {
    const newChat: any = await $fetch(`/api/topics/${topicId}/chats`, {
      method: 'POST',
      headers: { [headerName]: csrf() }
    })
    await fetchChats()
    // Make sure topic is expanded
    expandedTopics.value = new Set([...expandedTopics.value, topicId])
    router.push(`/chat/${newChat.id}`)
  } catch (err: any) {
    useToast().add({ title: '创建对话失败', description: err.message, color: 'error' })
  }
}

// Drag & Drop event handlers
function handleDragStart(chatId: string, event: DragEvent) {
  draggedChatId.value = chatId
  if (event.dataTransfer) {
    event.dataTransfer.effectAllowed = 'move'
    event.dataTransfer.setData('text/plain', chatId)
  }
}

function handleDragOver(topicId: string, event: DragEvent) {
  event.preventDefault()
  if (event.dataTransfer) {
    event.dataTransfer.dropEffect = 'move'
  }
  dragOverTopicId.value = topicId
}

function handleDragLeave(topicId: string) {
  if (dragOverTopicId.value === topicId) {
    dragOverTopicId.value = null
  }
}

async function handleDropOnTopic(topicId: string, event: DragEvent) {
  event.preventDefault()
  const chatId = draggedChatId.value || event.dataTransfer?.getData('text/plain')
  dragOverTopicId.value = null
  draggedChatId.value = null

  if (chatId && topicId) {
    await addChatToTopic(chatId, topicId)
    await fetchChats()
    expandedTopics.value = new Set([...expandedTopics.value, topicId])
  }
}

const dragOverStandalone = ref(false)

function handleDragOverStandalone(event: DragEvent) {
  event.preventDefault()
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'move'
  dragOverStandalone.value = true
}

function handleDragLeaveStandalone() {
  dragOverStandalone.value = false
}

async function handleDropOnStandalone(event: DragEvent) {
  event.preventDefault()
  const chatId = draggedChatId.value || event.dataTransfer?.getData('text/plain')
  dragOverStandalone.value = false
  draggedChatId.value = null

  if (chatId) {
    await addChatToTopic(chatId, null)
    await fetchChats()
  }
}

// Modal for "Add to Topic"
function openSelectTopicModal(chatId: string) {
  targetChatIdForTopicModal.value = chatId
  showSelectTopicModal.value = true
}

async function handleSelectTopicForChat(topicId: string) {
  if (targetChatIdForTopicModal.value && topicId) {
    await addChatToTopic(targetChatIdForTopicModal.value, topicId)
    await fetchChats()
    expandedTopics.value = new Set([...expandedTopics.value, topicId])
    targetChatIdForTopicModal.value = null
  }
}

function getChatActions(item: { id: string, label: string, topicId?: string | null }): DropdownMenuItem[][] {
  const isTopicChat = !!item.topicId
  const topicMenuItem = isTopicChat
    ? {
        label: 'Remove from Topic',
        icon: 'i-heroicons-folder-minus',
        onSelect: async () => {
          await addChatToTopic(item.id, null)
          await fetchChats()
        }
      }
    : {
        label: 'Add to Topic',
        icon: 'i-heroicons-folder-plus',
        onSelect: () => openSelectTopicModal(item.id)
      }

  return [[
    topicMenuItem,
    {
      label: 'Topic',
      icon: 'i-heroicons-sparkles',
      onSelect: async () => {
        const topic = await createTopicForChat(item.id)
        if (topic?.id) {
          await loadTopics()
          await fetchChats()
          expandedTopics.value = new Set([...expandedTopics.value, topic.id])
        }
      }
    },
    {
      label: 'Rename',
      icon: 'i-lucide-pencil',
      onSelect: () => renameChat(item.id, item.label === 'Untitled' ? '' : item.label)
    }
  ], [
    {
      label: 'Delete',
      icon: 'i-lucide-trash',
      color: 'error' as const,
      onSelect: () => deleteChat(item.id)
    }
  ]]
}

// Items for search and nav (all chats flat)
const searchGroups = computed(() => groups.value)

defineShortcuts({
  meta_o: () => {
    router.push('/')
  }
})
</script>

<template>
  <UDashboardGroup unit="rem">
    <UDashboardSidebar
      id="default"
      v-model:open="sidebarOpen"
      :min-size="12"
      collapsible
      resizable
      class="workspace-sidebar border-r border-default/70 py-3"
    >
      <template #header="{ collapsed }">
        <ULink
          v-if="!collapsed"
          to="/"
          class="flex items-center gap-2 px-1"
        >
          <span class="brand-mark flex size-7 items-center justify-center rounded-lg"><UIcon name="i-lucide-landmark" class="size-4" /></span>
          <span class="text-sm font-semibold text-highlighted">Banking Agent</span>
        </ULink>

        <UDashboardSidebarCollapse class="ms-auto" />
      </template>

      <template #default="{ collapsed }">
        <UNavigationMenu
          :items="[{
            label: '新建问答',
            to: '/',
            kbds: ['meta', 'o'],
            icon: 'i-lucide-circle-plus'
          }, {
            label: '搜索对话',
            icon: 'i-lucide-search',
            kbds: ['meta', 'k'],
            onSelect: () => { searchOpen = true }
          }, {
            label: '话题空间',
            to: '/topics',
            icon: 'i-heroicons-squares-2x2'
          }, {
            label: '知识库',
            to: '/knowledge-base',
            icon: 'i-lucide-library-big'
          }, {
            label: '我的知识库',
            to: '/personal-library',
            icon: 'i-lucide-folder-lock'
          }, {
            label: 'Wiki 导航',
            to: '/wiki',
            icon: 'i-lucide-book-open'
          }, {
            label: '我的记忆',
            to: '/memory',
            icon: 'i-lucide-bookmark-check'
          }, {
            label: '收藏',
            to: '/favorites',
            icon: 'i-lucide-star'
          }, {
            label: pendingApprovalCount ? `研究审批 · ${pendingApprovalCount}` : '研究审批',
            to: '/approvals',
            icon: 'i-lucide-clipboard-check'
          }]"
          :collapsed="collapsed"
          orientation="vertical"
        >
          <template #item-trailing="{ item }">
            <div
              v-if="item.kbds?.length"
              class="flex items-center gap-px opacity-0 group-hover:opacity-100 transition-opacity"
            >
              <UKbd
                v-for="kbd in item.kbds"
                :key="kbd"
                :value="kbd"
                size="sm"
                variant="soft"
                class="bg-accented/50"
              />
            </div>
          </template>
        </UNavigationMenu>

        <!-- Sidebar chat list (custom, not UNavigationMenu) -->
        <div
          v-if="!collapsed"
          class="flex-1 overflow-y-auto min-h-0 mt-1 px-2 space-y-0.5 text-sm"
        >
          <!-- Topic Groups (collapsible & drop targets) -->
          <template v-if="topics.length">
            <p class="text-[11px] font-semibold text-muted uppercase tracking-wider px-1.5 pt-3 pb-1">
              话题
            </p>
            <div
              v-for="topic in topics"
              :key="topic.id"
              class="space-y-0.5"
            >
              <!-- Topic header row (Drop target for dragging chats) -->
              <div
                class="group flex items-center gap-1 rounded-lg px-1.5 py-1.5 hover:bg-accented/50 cursor-pointer transition-all"
                :class="{ 'ring-2 ring-emerald-500 bg-emerald-500/10': dragOverTopicId === topic.id }"
                @click="toggleTopic(topic.id)"
                @dragover.prevent="handleDragOver(topic.id, $event)"
                @dragleave="handleDragLeave(topic.id)"
                @drop.prevent="handleDropOnTopic(topic.id, $event)"
              >
                <!-- Expand/collapse chevron -->
                <UIcon
                  :name="expandedTopics.has(topic.id) ? 'i-lucide-chevron-down' : 'i-lucide-chevron-right'"
                  class="w-3.5 h-3.5 text-muted shrink-0 transition-transform"
                />
                <span class="flex-1 truncate font-medium text-highlighted text-xs">
                  {{ topic.title || 'Untitled Topic' }}
                </span>

                <!-- "+" button: add chat to this topic -->
                <UButton
                  icon="i-lucide-plus"
                  color="neutral"
                  variant="ghost"
                  size="xs"
                  class="opacity-0 group-hover:opacity-100 transition-opacity shrink-0 rounded"
                  aria-label="在此话题下新建对话"
                  @click.stop="createChatInTopic(topic.id)"
                />
              </div>

              <!-- Topic child chats (shown when expanded, Draggable) -->
              <template v-if="expandedTopics.has(topic.id)">
                <div
                  v-for="chat in getTopicChats(topic.id)"
                  :key="chat.id"
                  draggable="true"
                  class="group relative flex items-center ml-5 rounded-lg px-2 py-1.5 hover:bg-accented/50 cursor-pointer transition-colors select-none active:opacity-60"
                  :class="{ 'bg-accented': route.path === `/chat/${chat.id}` }"
                  @click="router.push(`/chat/${chat.id}`)"
                  @dragstart="handleDragStart(chat.id, $event)"
                >
                  <UIcon
                    name="i-lucide-message-circle"
                    class="w-3 h-3 text-muted shrink-0 mr-1.5"
                  />
                  <span
                    class="flex-1 truncate text-xs"
                    :class="chat.label === 'Untitled' ? 'text-muted' : ''"
                  >
                    {{ chat.label || 'Untitled' }}
                  </span>
                  <!-- Chat actions "..." -->
                  <div
                    class="absolute right-1 opacity-0 group-hover:opacity-100 transition-opacity"
                    @click.stop
                  >
                    <UDropdownMenu
                      :items="getChatActions({ id: chat.id, label: chat.label, topicId: (chat as any).topicId })"
                      :content="{ align: 'end' }"
                    >
                      <UButton
                        as="div"
                        icon="i-lucide-ellipsis"
                        color="neutral"
                        variant="ghost"
                        size="xs"
                        class="rounded"
                        aria-label="Chat actions"
                      />
                    </UDropdownMenu>
                  </div>
                </div>
                <!-- Empty state for topic -->
                <p
                  v-if="!getTopicChats(topic.id).length"
                  class="ml-5 text-[11px] text-muted px-2 py-1 italic"
                >
                  No chats
                </p>
              </template>
            </div>
          </template>

          <!-- Standalone Chats (no topic, Draggable & Drop target to remove from topic) -->
          <template v-if="standaloneChats.length">
            <p
              class="text-[11px] font-semibold text-muted uppercase tracking-wider px-1.5 pt-3 pb-1 rounded-lg transition-all"
              :class="{ 'ring-2 ring-emerald-500 bg-emerald-500/10 text-emerald-400': dragOverStandalone }"
              @dragover.prevent="handleDragOverStandalone($event)"
              @dragleave="handleDragLeaveStandalone"
              @drop.prevent="handleDropOnStandalone($event)"
            >
              最近对话
            </p>
            <div
              v-for="chat in standaloneChats"
              :key="chat.id"
              draggable="true"
              class="group relative flex items-center rounded-lg px-1.5 py-1.5 hover:bg-accented/50 cursor-pointer transition-colors select-none active:opacity-60"
              :class="{ 'bg-accented': route.path === `/chat/${chat.id}` }"
              @click="router.push(`/chat/${chat.id}`)"
              @dragstart="handleDragStart(chat.id, $event)"
            >
              <span
                class="flex-1 truncate"
                :class="chat.label === 'Untitled' ? 'text-muted' : ''"
              >
                {{ chat.label?.replace(/^🌱\s*/, '') || 'Untitled' }}
              </span>
              <!-- Chat actions "..." -->
              <div
                class="absolute right-1 opacity-0 group-hover:opacity-100 group-has-data-[state=open]:opacity-100 transition-opacity"
                @click.stop
              >
                <UDropdownMenu
                  :items="getChatActions({ id: chat.id, label: chat.label, topicId: (chat as any).topicId })"
                  :content="{ align: 'end' }"
                >
                  <UButton
                    as="div"
                    icon="i-lucide-ellipsis"
                    color="neutral"
                    variant="link"
                    size="sm"
                    class="rounded-[5px] hover:bg-accented/50 focus-visible:bg-accented/50 data-[state=open]:bg-accented/50 cursor-pointer"
                    aria-label="Chat actions"
                    tabindex="-1"
                    @click.stop
                  />
                </UDropdownMenu>
              </div>
            </div>
          </template>
        </div>
      </template>

      <template #footer="{ collapsed }">
        <UserMenu
          v-if="loggedIn"
          :collapsed="collapsed"
        />
        <UButton
          v-else
          :label="collapsed ? '' : '使用 GitHub 登录'"
          icon="i-simple-icons:github"
          color="neutral"
          variant="ghost"
          class="w-full"
          @click="openInPopup('/auth/github')"
        />
      </template>
    </UDashboardSidebar>

    <UDashboardSearch
      v-model:open="searchOpen"
      placeholder="搜索对话…"
      :groups="[{
        id: 'links',
        items: [{
          label: 'New chat',
          to: '/',
          icon: 'i-lucide-circle-plus'
        }]
      }, ...searchGroups]"
    />

    <main class="workspace-canvas flex-1 flex min-w-0 overflow-hidden">
      <RouterView :key="route.path" />
    </main>

    <!-- Modal for "Add to Topic" -->
    <ModalSelectTopic
      v-if="showSelectTopicModal"
      v-model:open="showSelectTopicModal"
      :chat-id="targetChatIdForTopicModal || undefined"
      :topics="topics"
      @select-topic="handleSelectTopicForChat"
      @create-new-topic="targetChatIdForTopicModal ? createTopicForChat(targetChatIdForTopicModal) : null"
    />
  </UDashboardGroup>
</template>
