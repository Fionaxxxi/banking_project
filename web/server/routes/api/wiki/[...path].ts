import { defineHandler, HTTPError, getRouterParam, proxyRequest, getRequestURL } from 'nitro/h3'
import { createAgentHeaders, getAgentBaseUrl } from '../../../utils/agentClient'

export default defineHandler(async event => {
  const path = getRouterParam(event,'path') || ''
  if (!/^(online\/(search|page)|search|builds(?:\/[a-zA-Z0-9_-]+(?:\/(review|publish|projection\/rebuild|pages\/[a-zA-Z0-9_-]+\/sources))?)?)$/.test(path)) throw new HTTPError({statusCode:404,statusMessage:'Resource not found'})
  const headers = await createAgentHeaders(event)
  delete headers['Content-Type']
  return proxyRequest(event,`${getAgentBaseUrl()}/api/wiki/${path}${getRequestURL(event).search}`,{headers})
})
