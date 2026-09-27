import { z } from 'zod'
import { defineHandler, HTTPError } from 'nitro'
import { getValidatedRouterParams } from 'nitro/h3'
import { $fetch } from 'ofetch'
import { createAgentHeaders, getAgentBaseUrl } from '../../../utils/agentClient'

export default defineHandler(async (event) => {
  const { docId } = await getValidatedRouterParams(event, z.object({
    docId: z.string()
  }).parse)

  try {
    return await $fetch(`${getAgentBaseUrl()}/api/documents/${encodeURIComponent(docId)}`, {
      headers: await createAgentHeaders(event)
    })
  } catch (err: any) {
    throw new HTTPError({
      statusCode: err?.statusCode || 502,
      statusMessage: err?.data?.detail || err?.message || 'Unable to load document'
    })
  }
})
