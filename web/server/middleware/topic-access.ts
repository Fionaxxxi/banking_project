import { defineHandler } from 'nitro'
import { verifyTopicAccess } from '../utils/topicAccess'

export default defineHandler(async event => {
  const path = new URL(event.req.url).pathname
  const match = /^\/api\/topics\/([^/]+)(?:\/|$)/.exec(path)
  if (match && match[1] !== 'index') await verifyTopicAccess(event, decodeURIComponent(match[1]), event.req.method === 'DELETE' && path === `/api/topics/${match[1]}`)
})
