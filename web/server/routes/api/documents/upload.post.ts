import { defineHandler, HTTPError } from 'nitro'
import { readMultipartFormData } from 'nitro/h3'
import { createAgentHeaders, getAgentBaseUrl } from '../../../utils/agentClient'

export default defineHandler(async (event) => {
  const parts = await readMultipartFormData(event)
  const file = parts?.find(part => part.name === 'file' && part.data)
  if (!file) throw new HTTPError({ statusCode: 400, statusMessage: 'file is required' })
  const visibility = parts?.find(part => part.name === 'visibility')?.data.toString('utf8') || 'users'
  const subjectIds = parts?.find(part => part.name === 'subject_ids')?.data.toString('utf8') || ''
  const form = new FormData()
  form.append('file', new Blob([file.data], { type: file.type || 'application/octet-stream' }), file.filename || 'document')
  form.append('visibility', visibility)
  form.append('subject_ids', subjectIds)
  const response = await fetch(`${getAgentBaseUrl()}/api/documents/upload`, {
    method: 'POST',
    headers: await createAgentHeaders(event),
    body: form,
  })
  const body = await response.json().catch(() => ({}))
  if (!response.ok) throw new HTTPError({ statusCode: response.status, statusMessage: body?.detail || 'document upload failed' })
  return body
})
