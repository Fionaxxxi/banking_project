import { HTTPError } from 'nitro'
import type { HTTPEvent } from 'nitro/h3'
import { createAgentHeaders, getAgentBaseUrl } from './agentClient'

export async function verifyMessageSources(event: HTTPEvent, messages: any[], share = false, publicRead = false) {
  const assistant = messages.filter(message => message.role === 'assistant')
  if (!assistant.length) return
  const ids = assistant.map(message => message.parts?.find((part: any) => part.type === 'data-source-proof')?.data?.artifact_id)
  if (ids.some(id => typeof id !== 'string' || !id)) throw new HTTPError({ statusCode: 409, statusMessage: '来源待核验，无法读取或复制历史回答' })
  const response = await fetch(`${getAgentBaseUrl()}/api/knowledge/artifacts/check`, {
    method: 'POST', headers: await createAgentHeaders(event),
    body: JSON.stringify({ artifact_ids: ids, share, public_read: publicRead })
  })
  if (!response.ok) throw new HTTPError({ statusCode: response.status, statusMessage: '来源已更新、删除或不再可访问' })
}
