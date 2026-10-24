import { defineHandler } from 'nitro'
import { useDrizzle, tables } from '../../utils/drizzle'
import { verifyTopicAccess } from '../../utils/topicAccess'

export default defineHandler(async event => {
  const db = useDrizzle()
  const topics = await db.select().from(tables.topics)
  const visible = []
  for (const topic of topics) {
    try { await verifyTopicAccess(event,topic.id); visible.push(topic) } catch { /* Private, revoked and unknown derivations stay hidden. */ }
  }
  return visible.sort((a, b) => b.createdAt.getTime() - a.createdAt.getTime())
})


