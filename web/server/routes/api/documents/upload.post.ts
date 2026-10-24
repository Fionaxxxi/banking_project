import { defineHandler, HTTPError } from 'nitro'
import { readMultipartFormData } from 'nitro/h3'
import { createAgentHeaders, getAgentBaseUrl } from '../../../utils/agentClient'

export default defineHandler(async (event) => {
  const parts = await readMultipartFormData(event)
  const file = parts?.find(part => part.name === 'file' && part.data)
  if (!file) throw new HTTPError({ statusCode: 400, statusMessage: 'file is required' })
  // Multipart data is Uint8Array; its toString() returns comma-separated bytes.
  const textField = (name: string) => {
    const data = parts?.find(part => part.name === name)?.data
    return data ? new TextDecoder().decode(data) : ''
  }
  const visibility = textField('visibility') || 'users'
  const subjectIds = textField('subject_ids')
  const form = new FormData()
  form.append('file', new Blob([file.data], { type: file.type || 'application/octet-stream' }), file.filename || 'document')
  form.append('visibility', visibility)
  form.append('subject_ids', subjectIds)
  const headers = await createAgentHeaders(event)
  // fetch must generate the multipart boundary for this FormData body.
  delete headers['Content-Type']
  const response = await fetch(`${getAgentBaseUrl()}/api/documents/upload`, {
    method: 'POST',
    headers,
    body: form,
  })
  const body = await response.json().catch(() => ({}))
  if (!response.ok) throw new HTTPError({ statusCode: response.status, statusMessage: body?.detail || 'document upload failed' })
  return body
})
