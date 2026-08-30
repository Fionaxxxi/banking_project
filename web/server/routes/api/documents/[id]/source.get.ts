import { defineHandler, HTTPError, proxyRequest } from 'nitro/h3'
import { getValidatedRouterParams } from 'nitro/h3'
import { z } from 'zod'
import { createAgentHeaders, getAgentBaseUrl } from '../../../../utils/agentClient'

export default defineHandler(async (event) => {
  const { id } = await getValidatedRouterParams(event, z.object({
    id: z.string().min(1)
  }).parse)

  try {
    return await proxyRequest(
      event,
      `${getAgentBaseUrl()}/api/documents/${encodeURIComponent(id)}/source`,
      { headers: await createAgentHeaders(event) }
    )
  } catch (error: any) {
    throw new HTTPError({
      statusCode: error?.statusCode || 502,
      statusMessage: error?.statusMessage || 'Unable to open source document'
    })
  }
})
