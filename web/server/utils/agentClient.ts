import { createHmac } from 'node:crypto'
import type { HTTPEvent } from 'nitro/h3'
import { useUserSession } from './session'

function base64Url(value: string | Buffer) {
  return Buffer.from(value).toString('base64url')
}

function configuredList(name: string) {
  return new Set((process.env[name] || '').split(',').map(item => item.trim()).filter(Boolean))
}

export function getAgentBaseUrl() {
  return (process.env.AGENT_API_BASE || 'http://127.0.0.1:8000').replace(/\/$/, '')
}

export async function getAgentIdentity(event: HTTPEvent) {
  const session = await useUserSession(event)
  const userId = session.data.user?.id || session.id
  const username = session.data.user?.username || ''
  const adminIds = configuredList('WEB_ADMIN_USER_IDS')
  const isAdmin = adminIds.has(userId) || (username && adminIds.has(username))
  return { userId, tenantId: process.env.WEB_TENANT_ID || 'default', isAdmin }
}

export async function createAgentHeaders(event: HTTPEvent, requireAdmin = false): Promise<Record<string, string>> {
  const secret = process.env.JWT_SECRET || ''
  if (secret.length < 32) throw new Error('JWT_SECRET is missing or too short for Agent integration')
  const identity = await getAgentIdentity(event)
  if (requireAdmin && !identity.isAdmin) throw new Error('admin permission required')
  const now = Math.floor(Date.now() / 1000)
  const header = base64Url(JSON.stringify({ alg: 'HS256', typ: 'JWT' }))
  const payload = base64Url(JSON.stringify({
    sub: identity.userId, tenant_id: identity.tenantId,
    roles: identity.isAdmin ? ['admin', 'web_session'] : ['analyst', 'web_session'],
    permissions: identity.isAdmin ? ['*'] : ['read', 'search', 'research'],
    policy_version: 'v1', iss: process.env.JWT_ISSUER, aud: process.env.JWT_AUDIENCE,
    iat: now, exp: now + 300
  }))
  const unsigned = `${header}.${payload}`
  const signature = createHmac('sha256', secret).update(unsigned).digest('base64url')
  return { Authorization: `Bearer ${unsigned}.${signature}`, 'Content-Type': 'application/json', 'X-User-Id': identity.userId, 'X-Tenant-Id': identity.tenantId }
}

export function createServiceAgentHeaders(): Record<string, string> {
  const secret = process.env.JWT_SECRET || ''
  if (secret.length < 32) throw new Error('JWT_SECRET is missing or too short for Agent integration')
  const now = Math.floor(Date.now() / 1000)
  const header = base64Url(JSON.stringify({ alg: 'HS256', typ: 'JWT' }))
  const payload = base64Url(JSON.stringify({
    sub: 'web-service', tenant_id: process.env.WEB_TENANT_ID || 'default', roles: ['service', 'web_session'],
    permissions: ['read', 'search', 'research'], policy_version: 'v1',
    iss: process.env.JWT_ISSUER, aud: process.env.JWT_AUDIENCE, iat: now, exp: now + 300
  }))
  const unsigned = `${header}.${payload}`
  const signature = createHmac('sha256', secret).update(unsigned).digest('base64url')
  return { Authorization: `Bearer ${unsigned}.${signature}`, 'Content-Type': 'application/json' }
}
