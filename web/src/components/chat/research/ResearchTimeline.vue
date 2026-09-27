<script setup lang="ts">
import { ref } from 'vue'

defineProps<{ records?: Record<string, any>[] }>()
const open = ref(false)
</script>

<template>
  <div v-if="records?.length" class="border-t border-default pt-4">
    <button class="flex w-full items-center justify-between rounded-lg px-1 py-1 text-left text-sm font-medium text-highlighted" @click="open = !open">
      <span class="flex items-center gap-2"><UIcon name="i-lucide-history" class="size-4 text-muted" />审批时间线 <span class="text-xs font-normal text-muted">{{ records.length }} 条</span></span>
      <UIcon name="i-lucide-chevron-down" class="size-4 text-muted transition" :class="open ? 'rotate-180' : ''" />
    </button>
    <div v-if="open" class="mt-3 space-y-3 border-l border-default pl-4">
      <div v-for="record in records" :key="record.approval_id" class="relative text-xs text-muted">
        <span class="absolute -left-[1.22rem] top-1 size-2 rounded-full border border-default bg-default" />
        <p class="text-highlighted">{{ record.stage }} · {{ record.decision }}</p>
        <p class="mt-0.5">{{ new Date(record.decided_at).toLocaleString() }} · {{ record.actor_user_id }}</p>
        <p v-if="record.comment" class="mt-1">{{ record.comment }}</p>
      </div>
    </div>
  </div>
</template>
