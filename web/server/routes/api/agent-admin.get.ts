import { defineHandler, HTTPError } from 'nitro'
import { getQuery } from 'nitro/h3'
import { $fetch } from 'ofetch'
import { createAgentHeaders, getAgentBaseUrl } from '../../utils/agentClient'

export default defineHandler(async (event) => {
  const resource = String(getQuery(event).resource || '')
  if (!['users', 'departments', 'research-approval-policy', 'research-approvers'].includes(resource)) throw new HTTPError({ statusCode: 400, statusMessage: 'invalid resource' })
  try {
    return await $fetch(`${getAgentBaseUrl()}/api/admin/${resource}`, { headers: await createAgentHeaders(event, true) })
  } catch (error: any) {
    throw new HTTPError({ statusCode: error?.statusCode === 403 ? 403 : 502, statusMessage: error?.message || 'Agent admin request failed' })
  }
})
