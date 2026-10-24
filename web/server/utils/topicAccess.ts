import { HTTPError } from 'nitro'
import type { HTTPEvent } from 'nitro/h3'
import { useUserSession } from './session'
import { useDrizzle, tables, eq } from './drizzle'
import { verifyMessageSources } from './sourceProof'

export async function verifyTopicAccess(event: HTTPEvent, id: string, deleting = false) {
  const session = await useUserSession(event)
  const owner = session.data.user?.id || session.id!
  const db = useDrizzle()
  const topic = await db.query.topics.findFirst({ where: eq(tables.topics.id, id) })
  const main = topic && await db.query.chats.findFirst({ where: eq(tables.chats.id, topic.mainChatId) })
  if (!topic || !main || main.userId !== owner) throw new HTTPError({ statusCode: 404, statusMessage: 'Topic not found' })
  if (!deleting) {
    const chats = await db.query.chats.findMany({ where: eq(tables.chats.topicId, id), with: { messages: true } })
    const messages = chats.flatMap(chat => chat.messages)
    await verifyMessageSources(event, messages, true)
    if (!messages.some(message => message.role === 'assistant')) throw new HTTPError({ statusCode: 409, statusMessage: '话题来源待核验，请从已核验的企业问答创建' })
  }
  return topic
}

export async function topicSourceDocumentIds(id: string) {
  const chats = await useDrizzle().query.chats.findMany({ where: eq(tables.chats.topicId,id),with:{messages:true} })
  return new Set(chats.flatMap(chat=>chat.messages).flatMap(message=>(message.parts as any[] || []).filter(part=>part.type==='data-source-proof').flatMap(part=>(part.data?.sources || []).map((source:any)=>source.document_id))))
}
