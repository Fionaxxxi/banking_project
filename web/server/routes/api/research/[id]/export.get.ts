import { defineHandler, getQuery, getValidatedRouterParams, HTTPError, proxyRequest } from 'nitro/h3'
import { z } from 'zod'
import { createAgentHeaders, getAgentBaseUrl } from '../../../../utils/agentClient'

export default defineHandler(async (event) => {
  const { id } = await getValidatedRouterParams(event, z.object({ id: z.string().min(1) }).parse)
  const format = z.enum(['markdown', 'docx', 'pdf']).catch('markdown').parse(getQuery(event).format)
  try {
    return await proxyRequest(event, `${getAgentBaseUrl()}/api/research/jobs/${encodeURIComponent(id)}/export?format=${format}`, {
      headers: await createAgentHeaders(event),
    })
  } catch (error: any) {
    throw new HTTPError({ statusCode: error?.statusCode || 502, statusMessage: error?.statusMessage || 'Unable to export research report' })
  }
})
