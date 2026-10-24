import { $fetch } from 'ofetch'
import { createServiceAgentHeaders, getAgentBaseUrl } from './agentClient'
import { logger } from './logger'

/** Lightweight fallbacks used when a branch needs a topic before the async summarizer returns. */
export async function generateTopicTitle(seed: string): Promise<string> {
  const title = seed.trim() || '新话题'
  return title.length > 40 ? `${title.slice(0, 40)}...` : title
}

export async function generateInitialSoul(title: string, context: string, _messages: unknown[]): Promise<string> {
  return `# 话题认知: ${title}\n\n初始上下文：${context}`
}

export async function updateTopicSoul(currentSoul: string, feedback: Array<{ query?: string; answer?: string; isFavorite?: boolean; suggestion?: string }>): Promise<string> {
  const notes = feedback.map(item => `- ${item.isFavorite ? '认可' : '反馈'}：${item.suggestion || item.answer || item.query || ''}`).join('\n')
  return `${currentSoul || '# 话题认知'}\n\n## 最近反馈\n${notes}`
}

/**
 * Invokes Data Persistence Layer Infrastructure Summarizer Service.
 * The summarizer extracts topic discussion content, generates Title, Description, Soul.md, and Tags,
 * and directly persists all artifacts into data-persistence/data/topics/<topicId>/
 */
export async function requestTopicSummarizerFromPersistence(
  topicId: string,
  discussionText: string,
  customTitle?: string,
  existingInfo?: Record<string, any>,
  sourceArtifactIds: string[] = []
): Promise<{
  title: string
  description?: string
  soulContent: string
  tags?: string[]
} | null> {
  try {
    const res: any = await $fetch(`${getAgentBaseUrl()}/api/topics/summarize`, {
      method: 'POST',
      headers: createServiceAgentHeaders(),
      timeout: 70000,
      body: {
        topic_id: topicId,
        discussion_text: discussionText,
        custom_title: customTitle,
        existing_info: existingInfo,
        source_artifact_ids: sourceArtifactIds
      }
    })
    if (res && res.title) {
      return {
        title: res.title,
        description: res.description,
          soulContent: res.soulContent || res.soul_content,
        tags: res.tags || []
      }
    }
  } catch (err) {
    logger.warn('[PersistenceSummarizer] Failed to invoke data persistence summarizer service:', err)
  }
  return null
}
