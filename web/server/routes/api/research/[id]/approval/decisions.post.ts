import { defineHandler, HTTPError, readBody } from 'nitro/h3'
import { getValidatedRouterParams } from 'nitro/h3'
import { z } from 'zod'
import { createAgentHeaders, getAgentBaseUrl } from '../../../../../utils/agentClient'

const decisionSchema = z.object({
  decision: z.enum(['approve', 'revise', 'replan', 'reject', 'continue_with_gaps']),
  expected_version: z.number().int().positive(),
  comment: z.string().max(2000).optional(),
  plan_patch: z.record(z.string(), z.unknown()).optional(),
  replan_query: z.string().min(1).max(4000).optional(),
  excluded_evidence_ids: z.array(z.string()).optional(),
  rerun_task_ids: z.array(z.string()).optional(),
  section_feedback: z.record(z.string(), z.string()).optional(),
  idempotency_key: z.string().max(200).optional(),
})

export default defineHandler(async (event) => {
  const { id } = await getValidatedRouterParams(event, z.object({ id: z.string().min(1) }).parse)
  const body = decisionSchema.parse(await readBody(event))
  const response = await fetch(`${getAgentBaseUrl()}/api/research/jobs/${encodeURIComponent(id)}/approval/decisions`, {
    method: 'POST',
    headers: await createAgentHeaders(event),
    body: JSON.stringify(body),
  })
  if (!response.ok) {
    throw new HTTPError({ statusCode: response.status, statusMessage: await response.text() })
  }
  return response.json()
})
