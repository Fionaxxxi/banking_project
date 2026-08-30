import { defineHandler, HTTPError } from 'nitro'
import { readBody } from 'nitro/h3'
import { $fetch } from 'ofetch'
import { createAgentHeaders, getAgentBaseUrl } from '../../utils/agentClient'

export default defineHandler(async (event) => {
  const body = await readBody(event)
  const action = String(body?.action || '')
  const paths: Record<string, string> = { user: 'users', department: 'departments', acl: 'documents/acl', research_policy: 'research-approval-policy', research_approver: 'research-approvers' }
  if (!paths[action]) throw new HTTPError({ statusCode: 400, statusMessage: 'invalid action' })
  const { action: _action, ...payload } = body
  try {
    return await $fetch(`${getAgentBaseUrl()}/api/admin/${paths[action]}`, { method: 'POST', headers: await createAgentHeaders(event, true), body: payload })
  } catch (error: any) {
    throw new HTTPError({ statusCode: error?.statusCode === 403 ? 403 : 502, statusMessage: error?.message || 'Agent admin request failed' })
  }
})
