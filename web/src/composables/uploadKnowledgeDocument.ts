import { $fetch } from 'ofetch'

export async function uploadKnowledgeDocument(file: File, visibility: string, headers: Record<string, string>) {
  if (visibility !== 'users') throw new Error('共享资料请从知识库选择企业库上传。')
  const context: any = await $fetch('/api/knowledge/attachment-contexts', { method: 'POST', headers })
  const library: any = await $fetch('/api/knowledge/libraries', { method: 'POST', headers, body: {
    name: file.name, source_scope: 'attachment', context_id: context.context_id,
    expires_at_ms: context.expires_at_ms, idempotency_key: crypto.randomUUID()
  } })
  const form = new FormData()
  form.append('file', file)
  form.append('idempotency_key', crypto.randomUUID())
  const accepted: any = await $fetch(`/api/knowledge/libraries/${library.knowledge_base_id}/documents`, { method: 'POST', headers, body: form })
  const deadline = Date.now() + 300_000
  while (Date.now() < deadline) {
    const job: any = await $fetch(`/api/jobs/${encodeURIComponent(accepted.job_id)}`)
    if (job.status === 'succeeded') return { ...accepted, ...job.result, title: file.name, attachment_id: accepted.document_id }
    if (job.status === 'failed' || job.status === 'cancelled') throw new Error('附件处理失败，请检查文件后重试。')
    await new Promise(resolve => setTimeout(resolve, 1500))
  }
  throw new Error('文件已受理，仍在处理中，请稍后在知识库检查。')
}
