import { defineHandler, HTTPError } from 'nitro/h3'
import { createAgentHeaders, getAgentBaseUrl } from '../../../utils/agentClient'

export default defineHandler(async (event) => {
  const response = await fetch(`${getAgentBaseUrl()}/api/research/approvals/pending`, { headers: await createAgentHeaders(event) })
  if (!response.ok) throw new HTTPError({ statusCode: response.status, statusMessage: await response.text() })
  return response.json()
})
