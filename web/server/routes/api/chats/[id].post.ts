import fs from 'fs'
import path from 'path'
import { randomUUID } from 'node:crypto'
import type { UIMessage } from 'ai'
import { createUIMessageStream, createUIMessageStreamResponse } from 'ai'
import { z } from 'zod'
import { useUserSession } from '../../../utils/session'
import { useDrizzle, tables, eq, and } from '../../../utils/drizzle'
import { defineHandler, HTTPError } from 'nitro'
import { getValidatedRouterParams, readValidatedBody } from 'nitro/h3'
import { MODELS } from '../../../../shared/utils/models'
import { logger } from '../../../utils/logger'
import { recordAiCall } from '../../../utils/metrics'
import { syncTopicToDisk, ensureTopicDir } from '../../../utils/topicStorage'
import { createAgentHeaders, getAgentBaseUrl } from '../../../utils/agentClient'
import { verifyMessageSources } from '../../../utils/sourceProof'



export default defineHandler(async (event) => {
  const session = await useUserSession(event)

  const { id } = await getValidatedRouterParams(event, z.object({
    id: z.string()
  }).parse)

  const body = await readValidatedBody(event, z.object({
    model: z.string().optional(),
    mode: z.enum(['chat', 'deep_research']).optional(),
    retrieval_mode: z.enum(['hybrid', 'vector', 'bm25']).optional(),
    source_selection: z.object({ mode: z.enum(['enterprise_only', 'personal_only', 'attachment_only', 'mixed']), enterprise_knowledge_base_ids: z.array(z.string()).optional(), personal_knowledge_base_ids: z.array(z.string()).optional(), attachment_ids: z.array(z.string()).optional() }).strict().optional(),
    messages: z.array(z.custom<UIMessage>())
  }).parse)

  const selectedModel = (body.model && MODELS.some(m => m.value === body.model)) ? body.model : MODELS[0].value
  const messages = body.messages

  const db = useDrizzle()

  const chat = await db.query.chats.findFirst({
    where: (chat, { eq }) => eq(chat.id, id as string),
    with: {
      messages: true
    }
  })
  if (!chat) {
    throw new HTTPError({ statusCode: 404, statusMessage: 'Chat not found' })
  }


  if (chat.userId !== (session.data.user?.id || session.id!)) {
    throw new HTTPError({ statusCode: 404, statusMessage: 'Chat not found' })
  }

  const lastMessage = messages[messages.length - 1]
  if (lastMessage?.role !== 'user') throw new HTTPError({ statusCode: 400, statusMessage: 'A user message is required' })
  await verifyMessageSources(event, chat.messages)
  const hasPrivateHistory = chat.messages.some(message => message.role === 'assistant' && (message.parts as any[])?.some(part => part.type === 'data-source-proof' && part.data?.sources?.some((source: any) => source.source_scope !== 'enterprise')))
  if (hasPrivateHistory && !body.source_selection) throw new HTTPError({ statusCode: 409, statusMessage: '请明确选择这次使用的私人来源，不能自动切换到企业库' })
  if (body.source_selection && body.source_selection.mode !== 'enterprise_only' && (chat.topicId || chat.visibility === 'public')) throw new HTTPError({ statusCode: 409, statusMessage: '个人资料需在私人问答或研究中使用' })
  const queryText = lastMessage?.content || (lastMessage as any)?.parts?.[0]?.text || ''

  // Detect if chat needs title (first message turn or placeholder title)
  const messageCount = (chat.messages || []).length
  const needsTitle = messageCount <= 1 || !chat.title || chat.title === '' || chat.title === 'New Chat' || chat.title === 'Untitled' || chat.title === '新对话' || chat.title.endsWith('...')

  if (lastMessage?.role === 'user' && messages.length > 1) {
    const existing = await db.query.messages.findFirst({ where: eq(tables.messages.id, lastMessage.id) })
    if (existing && (existing.chatId !== id || existing.role !== 'user')) throw new HTTPError({ statusCode: 404, statusMessage: 'Message not found' })
    if (existing && JSON.stringify(existing.parts) !== JSON.stringify(lastMessage.parts)) {
      const invalidated = await fetch(`${getAgentBaseUrl()}/api/chat/memory/${encodeURIComponent(id)}`, { method: 'DELETE', headers: await createAgentHeaders(event) })
      if (!invalidated.ok) throw new HTTPError({ statusCode: 503, statusMessage: '会话记忆失效处理失败，请重试' })
      const ordered = [...chat.messages].sort((a,b) => Number(a.createdAt)-Number(b.createdAt))
      const position = ordered.findIndex(message => message.id === existing.id)
      for (const message of ordered.slice(position+1)) await db.delete(tables.messages).where(eq(tables.messages.id,message.id))
    }
    await db.insert(tables.messages).values({
      id: lastMessage.id,
      chatId: id as string,
      role: 'user',
      parts: lastMessage.parts
    }).onConflictDoUpdate({ target: tables.messages.id, set: { parts: lastMessage.parts } })
  }

  const abortController = new AbortController()
  event.runtime?.node?.req?.on('close', () => abortController.abort())
  let trustedAnswer = false
  const assistantMessageId = `assistant-${randomUUID()}`

  const stream = createUIMessageStream({
    // Persistence mode keeps browser and database message IDs identical.
    originalMessages: messages,
    generateId: () => assistantMessageId,
    onError: (err: any) => {
      console.error('[web-stream] onError occurred:', err)
      return err.message || 'An error occurred.'
    },
    execute: async ({ writer }) => {
      // Propagate the persisted assistant ID before any content chunks.
      // Otherwise the browser creates a temporary ID until the page reloads.
      writer.write({ type: 'start', messageId: assistantMessageId })
      let requestSucceeded = false
      try {

        // Fetch Topic Space context if chat is linked to a topic
        let topicInfo: any = null
        let topicDocIds: string[] = []
        let topicTitles: string[] = []
        if (chat.topicId) {
          topicInfo = await db.query.topics.findFirst({
            where: eq(tables.topics.id, chat.topicId)
          })
          if (topicInfo) {
            const topicDocs = await db.query.topicDocuments.findMany({
              where: and(
                eq(tables.topicDocuments.topicId, topicInfo.id),
                eq(tables.topicDocuments.isRemoved, false)
              )
            })
            topicDocIds = topicDocs.map(d => d.docId)
            topicTitles = topicDocs.map(d => d.title)
          }
        }

        // 1. Call real Python Agent API (port 8000)
        const agentBase = getAgentBaseUrl()
        const agentUrl = `${agentBase}/api/chat`
        const aiCallStart = Date.now()
        const agentHeaders = await createAgentHeaders(event)
        let agentData: any
        if (body.mode === 'deep_research') {
          writer.write({ type: 'data-agent-stage', data: { stage: 'understanding', detail: '正在拆解研究目标并规划依赖、工具与证据标准。' } })
          const created = await fetch(`${agentBase}/api/research/jobs`, {
            method: 'POST', headers: agentHeaders,
            body: JSON.stringify({ query: queryText, source_selection: body.source_selection, source_scope: ['local'], require_approval: true, require_evidence_approval: true, require_report_approval: true }),
            signal: abortController.signal
          })
          if (!created.ok) throw new Error(`Failed to create research job: ${created.statusText}`)
          const job: any = await created.json()
          writer.write({ type: 'data-agent-stage', data: { stage: 'awaiting_approval', detail: '研究计划已生成，等待用户审批后执行检索与工具调用。' } })
          writer.write({
            type: 'data-research-approval',
            data: {
              researchId: job.research_id,
              status: job.status,
              approvalStage: job.approval_stage,
              approvalRequestId: job.approval_request_id,
              plan: job.plan,
            }
          })
          agentData = {
            trace_id: job.research_id,
            source_manifest: { sources: job.request?.knowledge_sources || [] },
            status: 'clarification_required',
            answer: '研究计划已生成。请检查研究目标、子任务、知识来源和搜索预算，批准后才会开始检索。',
            message: `research_id=${job.research_id}; awaiting plan approval`,
            chat_title: queryText.trim().slice(0, 20),
            citations: [],
            retrieval_metrics: { requested_top_k: 0, accepted_count: 0, cited_count: 0, hit_rate: 0, citation_utilization: 0, retrieval_mode: 'research' }
          }
        } else {
          writer.write({ type: 'data-agent-stage', data: { stage: 'retrieving', detail: '正在执行权限过滤、混合检索与工具调用。' } })
          const agentRes = await fetch(agentUrl, {
          method: "POST",
          headers: agentHeaders,
          body: JSON.stringify({
            query: queryText,
            source_selection: body.source_selection,
            mode: body.mode || 'chat',
            session_id: id,
            top_k: 5,
            retrieval_mode: body.retrieval_mode || "hybrid",
            topic_id: chat.topicId || undefined,
            weight_mode: topicInfo?.weightMode || "auto",
            topic_doc_ids: topicDocIds,
            topic_titles: topicTitles,
            consecutive_no_new_docs_count: topicInfo?.consecutiveNoNewDocsCount || 0,
            is_first_message: needsTitle
          }),
          signal: abortController.signal
          })

          if (!agentRes.ok) throw new Error(`Failed to contact Agent Layer: ${agentRes.statusText}`)
          agentData = await agentRes.json()
          writer.write({ type: 'data-agent-stage', data: { stage: 'evidence', detail: '正在检查证据覆盖、来源与引用可追溯性。' } })
        }

        recordAiCall(Date.now() - aiCallStart)
        if (agentData.source_manifest?.sources?.length) {
          const check = await fetch(`${agentBase}/api/knowledge/artifacts/check`, { method: 'POST', headers: agentHeaders, body: JSON.stringify({ artifact_ids: [agentData.trace_id] }) })
          if (!check.ok) throw new Error('来源已变化，回答未发布')
          writer.write({ type: 'data-source-proof', data: { artifact_id: agentData.trace_id, sources: agentData.source_manifest.sources } })
        }

        trustedAnswer = !!agentData.source_manifest?.sources?.length && ['success', 'clarification_required'].includes(agentData.status)

        if (agentData.chat_title) {
          await db.update(tables.chats).set({ title: agentData.chat_title }).where(eq(tables.chats.id, id as string))
          writer.write({
            type: 'data-chat-title',
            data: { title: agentData.chat_title }
          })
        }

        const isValidResponse = agentData.status === "success" || agentData.status === "clarification_required"
        if (!isValidResponse) {
          const errMsg = agentData.message || "RAG retrieval error from Agent layer"
          const responseId = `err-msg-${Date.now()}`
          writer.write({
            type: 'text-start',
            id: responseId
          })
          writer.write({
            type: 'text-delta',
            id: responseId,
            delta: `Error: ${errMsg}`
          })
          writer.write({
            type: 'text-end',
            id: responseId
          })
          return
        }

        const rawAnswer = agentData.answer || agentData.message || ""
        writer.write({ type: 'data-agent-stage', data: { stage: 'generating', detail: '证据检查完成，正在组织最终回答。' } })
        const citationsList: any[] = agentData.citations || []
        writer.write({
          type: 'data-retrieval-metrics',
          data: agentData.retrieval_metrics || { requested_top_k: 5, accepted_count: citationsList.length, cited_count: citationsList.length, hit_rate: Math.min(citationsList.length, 5) / 5, citation_utilization: citationsList.length ? 1 : 0, retrieval_mode: body.retrieval_mode || 'hybrid' }
        })

        // If chat belongs to a topic, accumulate citations into topic_documents pool & update anti-echo-chamber counter
        if (chat.topicId && citationsList.length > 0) {
          try {
            let hasNewDocs = false
            for (const cit of citationsList) {
              const docId = cit.doc_id || `doc_${Date.now()}`
              const title = cit.title || docId
              const snippet = cit.snippet || ''

              const existingDoc = await db.query.topicDocuments.findFirst({
                where: and(
                  eq(tables.topicDocuments.topicId, chat.topicId),
                  eq(tables.topicDocuments.docId, docId)
                )
              })

              if (existingDoc) {
                await db.update(tables.topicDocuments).set({
                  recallCount: existingDoc.recallCount + 1,
                  lastRecalledAt: new Date(),
                  snippet: snippet || existingDoc.snippet
                }).where(eq(tables.topicDocuments.id, existingDoc.id))
              } else {
                hasNewDocs = true
                await db.insert(tables.topicDocuments).values({
                  topicId: chat.topicId,
                  docId,
                  title,
                  sourceUrl: cit.source_url || null,
                  snippet,
                  recallCount: 1,
                  score: cit.score ? Math.round(cit.score * 100) : null
                })
              }

              // Physical document file persistence directly to data-persistence/data/topics/<topicId>/documents/
              try {
                const topicDir = ensureTopicDir(chat.topicId)
                const docsFolder = path.join(topicDir, 'documents')
                if (!fs.existsSync(docsFolder)) {
                  fs.mkdirSync(docsFolder, { recursive: true })
                }
                const safeTitle = title.replace(/[^a-zA-Z0-9_\-\.\u4e00-\u9fa5]/g, '_')
                const filePath = path.join(docsFolder, `${docId}_${safeTitle}.txt`)
                const fileText = `Title: ${title}\nSource: ${cit.source_url || 'RAG Retrieval'}\nScore: ${cit.score || ''}\n\nContent:\n${snippet}`
                fs.writeFileSync(filePath, fileText, 'utf-8')
              } catch (fileErr) {
                console.error('[TopicDocFileSaveError]', fileErr)
              }
            }


            // Update anti-echo-chamber counter & sync to disk folder
            if (topicInfo) {
              const newCount = hasNewDocs ? 0 : (topicInfo.consecutiveNoNewDocsCount || 0) + 1
              await db.update(tables.topics)
                .set({ consecutiveNoNewDocsCount: newCount })
                .where(eq(tables.topics.id, chat.topicId))

              const latestTopic = await db.query.topics.findFirst({ where: eq(tables.topics.id, chat.topicId) })
              const latestDocs = await db.query.topicDocuments.findMany({ where: eq(tables.topicDocuments.topicId, chat.topicId) })
              if (latestTopic) {
                syncTopicToDisk(latestTopic.id, latestTopic, latestTopic.soulContent, latestDocs)
              }
            }
          } catch (docErr) {
            console.error('[TopicDocPoolUpdateError]', docErr)
          }
        }


        // 2. Replace [N] markers with :cite-mark{index="N"} — only pass index.
        let processedAnswer = rawAnswer
        for (let i = 0; i < citationsList.length; i++) {
          const idx = i + 1
          processedAnswer = processedAnswer.split(`[${idx}]`).join(` :cite-mark{index="${idx}"}`)
        }



        // 3. Write RAG search tool invocation — full ChunkCitation array in output.
        //    Sources.vue deduplicates by doc_id; CiteMark looks up by index.
        const toolCallId = `call_${Date.now()}`
        writer.write({
          type: 'tool-input-available',
          toolCallId,
          toolName: 'rag_search',
          input: { query: queryText }
        })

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
            source: cit.source ?? null,
            dependency: cit.dependency ?? null,
            evidence_id: cit.evidence_id ?? null,
          }))
        })


        // 4. Stream answer text chunk-by-chunk to simulate real-time typing
        const responseId = `assistant-msg-${Date.now()}`
        writer.write({
          type: 'text-start',
          id: responseId
        })

        const chunkSize = 24
        for (let i = 0; i < processedAnswer.length; i += chunkSize) {
          if (agentData.source_manifest?.sources?.length) {
            const current = await fetch(`${agentBase}/api/knowledge/artifacts/check`, { method: 'POST', headers: agentHeaders, body: JSON.stringify({ artifact_ids: [agentData.trace_id] }) })
            if (!current.ok) throw new Error('Source access changed during response')
          }
          const chunk = processedAnswer.slice(i, i + chunkSize)
          writer.write({
            type: 'text-delta',
            id: responseId,
            delta: chunk
          })
        }

        writer.write({
          type: 'text-end',
          id: responseId
        })
        requestSucceeded = true

      } catch (err: any) {
        console.error('[web-post] error in agent call:', err)
        const responseId = `err-msg-${Date.now()}`
        writer.write({
          type: 'text-start',
          id: responseId
        })
        writer.write({
          type: 'text-delta',
          id: responseId,
          delta: `Failed to retrieve answer from Agent Layer: ${err.message}`
        })
        writer.write({
          type: 'text-end',
          id: responseId
        })
      } finally {
        writer.write({ type: 'data-agent-stage', data: requestSucceeded
          ? { stage: 'completed', detail: '回答、引用与检索指标已生成。' }
          : { stage: 'failed', detail: 'Agent 执行失败，请查看错误信息后重试。' } })
        writer.write({ type: 'finish', finishReason: 'stop' })
      }
    },
    onFinish: async ({ messages }) => {
      try {
        if (!trustedAnswer) return
        const generated = messages.filter(message => message.id === assistantMessageId && message.role === 'assistant')
        await verifyMessageSources(event, generated)
        await db.insert(tables.messages).values(messages.filter(message => message.id === assistantMessageId || (message.id === lastMessage.id && message.role === 'user')).map(message => ({
          id: message.id,
          chatId: chat.id,
          role: message.role as 'user' | 'assistant',
          parts: message.parts
        }))).onConflictDoNothing()
      } catch (dbErr) {
        console.error('[web-onFinish] DB save error:', dbErr)
      }
    }
  })

  return createUIMessageStreamResponse({
    stream
  })
})
