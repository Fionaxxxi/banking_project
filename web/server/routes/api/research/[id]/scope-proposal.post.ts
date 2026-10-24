import { defineHandler, HTTPError, getRouterParam, readBody } from 'nitro/h3'
import { createAgentHeaders,getAgentBaseUrl } from '../../../../utils/agentClient'
export default defineHandler(async event=>{
  const id=getRouterParam(event,'id') || ''
  if(!/^[a-zA-Z0-9_-]+$/.test(id))throw new HTTPError({statusCode:404,statusMessage:'Research not found'})
  const response=await fetch(`${getAgentBaseUrl()}/api/research/jobs/${id}/scope-proposal`,{method:'POST',headers:await createAgentHeaders(event),body:JSON.stringify(await readBody(event))})
  if(!response.ok)throw new HTTPError({statusCode:response.status,statusMessage:'来源或预算变更未受理，请检查状态与权限'})
  return response.json()
})
