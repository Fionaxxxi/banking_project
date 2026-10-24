import { defineHandler, HTTPError } from 'nitro'
import { getValidatedRouterParams, readValidatedBody } from 'nitro/h3'
import { useUserSession } from '../../../../utils/session'
import { useDrizzle, tables, eq, and } from '../../../../utils/drizzle'
import { z } from 'zod'
import { verifyMessageSources } from '../../../../utils/sourceProof'


export default defineHandler(async (event) => {
  const session = await useUserSession(event)

  const { id } = await getValidatedRouterParams(event, z.object({
    id: z.string()
  }).parse)

  const { visibility } = await readValidatedBody(event, z.object({
    visibility: z.enum(['public', 'private'])
  }).parse)

  const db = useDrizzle()

  const chat = await db.query.chats.findFirst({
    where: (chat) => and(
      eq(chat.id, id as string),
      eq(chat.userId, session.data.user?.id || session.id!)
    )
  })

  if (!chat) {
    throw new HTTPError({ statusCode: 404, statusMessage: 'Chat not found' })
  }
  if (visibility === 'public') {
    const messages = await db.query.messages.findMany({ where: eq(tables.messages.chatId, id) })
    await verifyMessageSources(event, messages, true)
  }

  const [updated] = await db.update(tables.chats)
    .set({ visibility })
    .where(and(
      eq(tables.chats.id, id as string),
      eq(tables.chats.userId, session.data.user?.id || session.id!)
    ))
    .returning()

  if (!updated) {
    throw new HTTPError({ statusCode: 404, statusMessage: 'Chat not found' })
  }

  return updated
})
