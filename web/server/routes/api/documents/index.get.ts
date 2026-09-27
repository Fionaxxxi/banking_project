import { defineHandler, HTTPError } from 'nitro'
import { getQuery } from 'nitro/h3'
import { $fetch } from 'ofetch'
import { createAgentHeaders, getAgentBaseUrl } from '../../../utils/agentClient'

export default defineHandler(async (event) => {
  const query = getQuery(event)
  try {
    return await $fetch(`${getAgentBaseUrl()}/api/documents`, {
      headers: await createAgentHeaders(event),
      query: {
        page: query.page || 1,
        page_size: query.page_size || 20,
        q: query.q || '',
        source_type: query.source_type || 'all',
        ownership: query.ownership || 'all'
      }
    })
  } catch (error: any) {
    throw new HTTPError({
      statusCode: error?.statusCode || 502,
      statusMessage: error?.data?.detail || error?.message || 'Unable to load knowledge documents'
    })
  }
})
