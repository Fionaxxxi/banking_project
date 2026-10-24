import { defineHandler, HTTPError } from 'nitro'
import { getValidatedRouterParams } from 'nitro/h3'
import { useUserSession } from '../../../utils/session'
import { useDrizzle, tables, eq, and } from '../../../utils/drizzle'
import { z } from 'zod'
import { createAgentHeaders,getAgentBaseUrl } from '../../../utils/agentClient'


export default defineHandler(async (event) => {
  const session = await useUserSession(event)

  const { id } = await getValidatedRouterParams(event, z.object({
    id: z.string()
  }).parse)

  const db = useDrizzle()

  const owned=await db.query.chats.findFirst({where:and(eq(tables.chats.id,id),eq(tables.chats.userId,session.data.user?.id || session.id!))})
  if(!owned)throw new HTTPError({statusCode:404,statusMessage:'Chat not found'})
  const invalidated=await fetch(`${getAgentBaseUrl()}/api/chat/memory/${encodeURIComponent(id)}`, { method: 'DELETE',headers:await createAgentHeaders(event) })
  if(!invalidated.ok)throw new HTTPError({statusCode:503,statusMessage:'会话记忆失效处理失败，请重试'})

  return await db.delete(tables.chats)
    .where(and(eq(tables.chats.id, id as string), eq(tables.chats.userId, session.data.user?.id || session.id!)))
    .returning()
})

