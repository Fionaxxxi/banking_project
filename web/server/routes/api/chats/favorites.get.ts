import { defineHandler } from 'nitro'
import { useUserSession } from '../../../utils/session'
import { useDrizzle, tables, eq } from '../../../utils/drizzle'
import { verifyMessageSources } from '../../../utils/sourceProof'

export default defineHandler(async (event) => {
  const session = await useUserSession(event)
  const db = useDrizzle()
  const chats = await db.query.chats.findMany({ where: eq(tables.chats.userId, session.data.user?.id || session.id!), with: { messages: true } })
  const result = []
  for (const chat of chats) {
    const favorites = chat.messages.filter(message => message.isFavorite)
    if (!favorites.length) continue
    try {
      await verifyMessageSources(event, favorites)
      result.push({ id: chat.id, title: chat.title, lastFavoritedAt: chat.updatedAt, favoriteMessages: favorites })
    } catch { /* Revoked or unverified material is never served from a disk cache. */ }
  }
  return result
})
