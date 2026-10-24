import { defineHandler, HTTPError, getRouterParam, proxyRequest, getRequestURL } from 'nitro/h3'
import { createAgentHeaders, getAgentBaseUrl } from '../../../utils/agentClient'

export default defineHandler(async (event) => {
  const path = getRouterParam(event, 'path') || ''
  const allowed = /^(libraries(?:\/[a-zA-Z0-9_-]+(?:\/(?:documents|vision-policy))?)?|documents\/[a-zA-Z0-9_-]+(?:\/acl|\/inspect|\/cells|\/versions(?:\/[a-zA-Z0-9_-]+\/(?:source|parse|review|previews\/[1-9][0-9]*))?)?|derived\/[a-zA-Z0-9_-]+|calculations|attachment-contexts|artifacts\/check|chat)$/
  if (!allowed.test(path)) throw new HTTPError({ statusCode: 404, statusMessage: 'Resource not found' })
  const headers = await createAgentHeaders(event)
  delete headers['Content-Type']
  const target = path === 'chat' ? '/api/chat' : `/api/knowledge/${path}`
  return proxyRequest(event, `${getAgentBaseUrl()}${target}${getRequestURL(event).search}`, { headers })
})
