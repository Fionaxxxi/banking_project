import { defineHandler } from 'nitro'
import { $fetch } from 'ofetch'
import { createAgentHeaders, getAgentBaseUrl } from '../../utils/agentClient'

export default defineHandler(async (event) => {
  const headers = await createAgentHeaders(event)
  const [ready, access, tools] = await Promise.all([
    $fetch(`${getAgentBaseUrl()}/ready`),
    $fetch(`${getAgentBaseUrl()}/api/access/documents`, { headers }),
    $fetch(`${getAgentBaseUrl()}/api/tools`, { headers })
  ])
  return { connected: true, ready, identity: access, tool_count: Array.isArray(tools) ? tools.length : 0 }
})
