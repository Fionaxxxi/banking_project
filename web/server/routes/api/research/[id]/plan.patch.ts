import { defineHandler, HTTPError, readBody } from 'nitro/h3'
import { getValidatedRouterParams } from 'nitro/h3'
import { z } from 'zod'
import { createAgentHeaders, getAgentBaseUrl } from '../../../../utils/agentClient'

const planPatchSchema = z.object({
  expected_version: z.number().int().positive(),
  objective: z.string().min(1).optional(),
  tasks: z.array(z.record(z.string(), z.unknown())).optional(),
  source_scope: z.array(z.string()).optional(),
  max_total_searches: z.number().int().min(1).max(100).optional(),
  max_parallel_tasks: z.number().int().min(1).max(10).optional(),
  report_spec: z.record(z.string(), z.unknown()).optional(),
})

export default defineHandler(async (event) => {
  const { id } = await getValidatedRouterParams(event, z.object({ id: z.string().min(1) }).parse)
  const body = planPatchSchema.parse(await readBody(event))
  const response = await fetch(`${getAgentBaseUrl()}/api/research/jobs/${encodeURIComponent(id)}/plan`, {
    method: 'PATCH',
    headers: await createAgentHeaders(event),
    body: JSON.stringify(body),
  })
  if (!response.ok) {
    throw new HTTPError({ statusCode: response.status, statusMessage: await response.text() })
  }
  return response.json()
})
