import { defineHandler, HTTPError } from 'nitro/h3'
import { getValidatedRouterParams } from 'nitro/h3'
import { z } from 'zod'
import { createAgentHeaders, getAgentBaseUrl } from '../../../../utils/agentClient'

export default defineHandler(async (event) => {
  const { id } = await getValidatedRouterParams(event, z.object({ id: z.string().min(1) }).parse)
  const response = await fetch(`${getAgentBaseUrl()}/api/research/jobs/${encodeURIComponent(id)}/approval`, {
    headers: await createAgentHeaders(event),
  })
  if (!response.ok) {
    throw new HTTPError({ statusCode: response.status, statusMessage: await response.text() })
  }
  return response.json()
})
