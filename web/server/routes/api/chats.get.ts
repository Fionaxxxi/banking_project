import { defineHandler } from 'nitro'
import { useUserSession } from '../../utils/session'
import { useDrizzle, tables, eq } from '../../utils/drizzle'
import { verifyMessageSources } from '../../utils/sourceProof'

export default defineHandler(async (event) => {
  const session = await useUserSession(event)
  const db = useDrizzle()
  const userId = session.data.user?.id || session.id!

  const candidates = await db.query.chats.findMany({where: eq(tables.chats.userId,userId),with:{messages:true}})
  const userChats = []
  for (const candidate of candidates) {
    try {
      await verifyMessageSources(event,candidate.messages)
      const {messages,...chat}=candidate
      userChats.push(chat)
    } catch { /* Derived titles of revoked/unverified answers are quarantined too. */ }
  }

  return userChats.sort((a, b) => new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime())
})
