const messages: Record<string, string> = {
  authentication_failed: '身份验证失败，请重新登录。',
  authorization_failed: '你没有权限访问该内容。',
  retrieval_failed: '知识库检索失败，请稍后重试。',
  network_error: '网络连接失败，请稍后重试。',
}

export function getErrorMessage(status?: string, fallback?: string): string {
  return (status && messages[status]) || fallback || '请求失败，请稍后重试。'
}
