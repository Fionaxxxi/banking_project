import { defineHandler, HTTPError, getRouterParam, proxyRequest } from 'nitro/h3'
import { createAgentHeaders, getAgentBaseUrl } from '../../../utils/agentClient'

export default defineHandler(async event => {
  const path = getRouterParam(event,'path') || ''
  if (!/^(items(?:\/[a-zA-Z0-9_-]+\/decision)?|sessions\/[a-zA-Z0-9_-]+\/invalidate)$/.test(path)) throw new HTTPError({statusCode:404,statusMessage:'Resource not found'})
  const headers = await createAgentHeaders(event)
  delete headers['Content-Type']
  return proxyRequest(event,`${getAgentBaseUrl()}/api/memory/${path}`,{headers})
})
