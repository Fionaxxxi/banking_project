import type { UIMessage } from 'ai'
import { createUIMessageStream, createUIMessageStreamResponse } from 'ai'
import { z } from 'zod'
import { defineHandler, HTTPError } from 'nitro'
import { readValidatedBody } from 'nitro/h3'
import { useUserSession } from '../../../utils/session'
import { useDrizzle, tables, eq, and } from '../../../utils/drizzle'
import { logger } from '../../../utils/logger'
import { createAgentHeaders, getAgentBaseUrl } from '../../../utils/agentClient'

export default defineHandler(async (event) => {
  const session = await useUserSession(event)
  const db = useDrizzle()

  // Accept standard AI SDK body format: messages array + extra context fields
  const body = await readValidatedBody(event, z.object({
    messages: z.array(z.custom<UIMessage>()),
    selectedText: z.string().optional(),
    contextText: z.string().optional(),
    topicId: z.string().optional(),
    source_selection: z.object({ mode: z.string() }).passthrough().optional(),
  }).strict().parse)
  if (body.source_selection && body.source_selection.mode !== 'enterprise_only') throw new HTTPError({ statusCode: 409, statusMessage: '私人来源请在原问答中继续提问' })

  const { messages, selectedText, topicId } = body

  // Get last user message as the query
  const lastUserMsg = [...messages].reverse().find(m => m.role === 'user')
  const cleanQuery = lastUserMsg
    ? lastUserMsg.parts
        ?.filter((p: any) => p.type === 'text')
        ?.map((p: any) => p.text)
        ?.join('') || ''
    : ''

  const cleanSelected = (selectedText || '').trim()

  // Keep retrieval compact. A selected source can itself be an earlier AI
  // answer containing refusal text; appending it would contaminate retrieval.
  let queryText = ''
  if (cleanSelected && cleanQuery) {
    queryText = `围绕划选内容「${cleanSelected}」回答：${cleanQuery}`
  } else if (cleanSelected) {
    queryText = `用户划选了「${cleanSelected}」，请围绕此内容进行介绍和说明。`
  } else {
    queryText = cleanQuery
  }

  // Include prior conversation history for multi-turn context
  const historyMessages: any[] = []
  for (const msg of messages.slice(0, -1)) {
    // skip non-user/assistant
    if (msg.role !== 'user' && msg.role !== 'assistant') continue
    const text = msg.parts
      ?.filter((p: any) => p.type === 'text')
      ?.map((p: any) => p.text)
      ?.join('') || ''
    if (text) {
      historyMessages.push({ role: msg.role, content: text })
    }
  }

  // Fetch Topic RAG info if topicId is provided
  let topicDocIds: string[] = []
  let topicInfo: any = null
  if (topicId) {
    topicInfo = await db.query.topics.findFirst({
      where: eq(tables.topics.id, topicId)
    })
    if (topicInfo) {
      const owner = await db.query.chats.findFirst({ where: and(eq(tables.chats.id, topicInfo.mainChatId), eq(tables.chats.userId, session.data.user?.id || session.id!)) })
      if (!owner) throw new HTTPError({ statusCode: 404, statusMessage: 'Topic not found' })
      const topicDocs = await db.query.topicDocuments.findMany({
        where: and(
          eq(tables.topicDocuments.topicId, topicInfo.id),
          eq(tables.topicDocuments.isRemoved, false)
        )
      })
      topicDocIds = topicDocs.map(d => d.docId)
    }
  }

  const abortController = new AbortController()
  event.runtime?.node?.req?.on('close', () => abortController.abort())

  const stream = createUIMessageStream({
    onError: (err: any) => {
      logger.error('[temp-ask] Error during stream:', err)
      return err.message || '服务异常，请稍后重试。'
    },
    execute: async ({ writer }) => {
      // 1. Send query directly to Python Agent layer (identical to standard chat)
      const agentUrl = `${getAgentBaseUrl()}/api/chat`
      let agentRes: Response
      try {
        agentRes = await fetch(agentUrl, {
          method: "POST",
          headers: await createAgentHeaders(event),
          body: JSON.stringify({
            query: queryText,
            session_id: `temp_${Date.now()}`,
            top_k: 5,
            retrieval_mode: "hybrid",
            topic_id: topicId || undefined,
            weight_mode: topicInfo?.weightMode || "auto",
            topic_doc_ids: topicDocIds,
            consecutive_no_new_docs_count: topicInfo?.consecutiveNoNewDocsCount || 0
          }),
          signal: abortController.signal
        })
      } catch (err: any) {
        logger.error("[temp-ask] Failed to reach Agent layer on port 8000:", err)
        throw new Error("Agent 后台服务连接异常，请稍后重试。")
      }

      if (!agentRes.ok) {
        throw new Error(`Agent层通信失败 (${agentRes.status})`)
      }

      const agentData = await agentRes.json()
      const rawAnswer = agentData.answer || agentData.message || agentData.response || ""
      const citationsList: any[] = agentData.citations || []
      writer.write({
        type: 'data-retrieval-metrics',
        data: agentData.retrieval_metrics || { requested_top_k: 5, accepted_count: citationsList.length, cited_count: citationsList.length, hit_rate: Math.min(citationsList.length, 5) / 5, citation_utilization: citationsList.length ? 1 : 0, retrieval_mode: 'hybrid' }
      })

      // 2. Write rag_search tool result if citations returned from Agent
      if (citationsList.length > 0) {
        const toolCallId = `call_${Date.now()}`
        writer.write({
          type: 'tool-input-available',
          toolCallId,
          toolName: 'rag_search',
          input: { query: cleanQuery }
        } as any)

        writer.write({
          type: 'tool-output-available',
          toolCallId,
          output: citationsList.map((cit: any, i: number) => ({
            index: i + 1,
            doc_id: cit.doc_id || `doc_${i}`,
            chunk_id: cit.chunk_id || `chunk_${i}`,
            title: cit.title || cit.doc_id || `Document ${i + 1}`,
            source_url: cit.source_url || `https://local-document/${cit.doc_id}`,
            chunk_text: cit.snippet || '',
            page_start: cit.page_start ?? null,
            page_end: cit.page_end ?? null,
            table_id: cit.table_id || '',
            cell_range: cit.cell_range || '',
            source_regions: cit.source_regions || [], location_status: cit.location_status || 'unavailable',
            score: cit.score ?? null,
          }))
        } as any)
      }

      // 3. Replace [N] markers with :cite-mark{index="N"} for citation badges
      let processedAnswer = rawAnswer
      for (let i = 0; i < citationsList.length; i++) {
        const idx = i + 1
        processedAnswer = processedAnswer.split(`[${idx}]`).join(` :cite-mark{index="${idx}"}`)
      }

      // 4. Stream response text deltas to UI
      const responseId = `temp_resp_${Date.now()}`
      writer.write({ type: 'text-start', id: responseId })

      const chunkSize = 4
      for (let i = 0; i < processedAnswer.length; i += chunkSize) {
        const chunk = processedAnswer.slice(i, i + chunkSize)
        writer.write({
          type: 'text-delta',
          id: responseId,
          delta: chunk
        })
        await new Promise(resolve => setTimeout(resolve, 15))
      }

      writer.write({ type: 'text-end', id: responseId })
    }
  })

  return createUIMessageStreamResponse({ stream })
})
