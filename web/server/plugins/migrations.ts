import { mkdir } from 'node:fs/promises'
import { definePlugin } from 'nitro'
import { migrate } from 'drizzle-orm/libsql/migrator'
import { useDrizzle } from '../utils/drizzle'

export default definePlugin(async () => {
  await mkdir('.data', { recursive: true })

  const db = useDrizzle()
  await migrate(db, {
    migrationsFolder: 'server/database/migrations'
  })

  await db.$client.execute('CREATE TABLE IF NOT EXISTS topics (id TEXT PRIMARY KEY, title TEXT NOT NULL, main_chat_id TEXT NOT NULL, soul_content TEXT NOT NULL DEFAULT "", description TEXT, weight_mode TEXT NOT NULL DEFAULT "auto", tags TEXT, status TEXT NOT NULL DEFAULT "ready", consecutive_no_new_docs_count INTEGER NOT NULL DEFAULT 0, created_at INTEGER NOT NULL)')

  const topicColumns = await db.$client.execute('PRAGMA table_info(topics)')
  const existingColumns = new Set(
    topicColumns.rows.map(row => String(row.name))
  )
  const missingColumns = [
    ['description', 'TEXT'],
    ['weight_mode', 'TEXT NOT NULL DEFAULT "auto"'],
    ['tags', 'TEXT'],
    ['status', 'TEXT NOT NULL DEFAULT "ready"'],
    ['consecutive_no_new_docs_count', 'INTEGER NOT NULL DEFAULT 0']
  ] as const

  for (const [name, definition] of missingColumns) {
    if (!existingColumns.has(name)) {
      await db.$client.execute(
        `ALTER TABLE topics ADD COLUMN ${name} ${definition}`
      )
    }
  }

  const chatColumns = await db.$client.execute('PRAGMA table_info(chats)')
  const existingChatColumns = new Set(
    chatColumns.rows.map(row => String(row.name))
  )
  const missingChatColumns = [
    ['visibility', 'TEXT NOT NULL DEFAULT "private"'],
    ['topic_id', 'TEXT'],
    ['is_branch', 'INTEGER NOT NULL DEFAULT 0'],
    ['parent_chat_id', 'TEXT'],
    ['parent_message_id', 'TEXT']
  ] as const

  for (const [name, definition] of missingChatColumns) {
    if (!existingChatColumns.has(name)) {
      await db.$client.execute(
        `ALTER TABLE chats ADD COLUMN ${name} ${definition}`
      )
    }
  }

  const messageColumns = await db.$client.execute('PRAGMA table_info(messages)')
  const existingMessageColumns = new Set(
    messageColumns.rows.map(row => String(row.name))
  )
  const missingMessageColumns = [
    ['is_favorite', 'INTEGER NOT NULL DEFAULT 0'],
    ['suggestion_text', 'TEXT']
  ] as const

  for (const [name, definition] of missingMessageColumns) {
    if (!existingMessageColumns.has(name)) {
      await db.$client.execute(
        `ALTER TABLE messages ADD COLUMN ${name} ${definition}`
      )
    }
  }

  await db.$client.execute('CREATE INDEX IF NOT EXISTS chats_topic_id_idx ON chats(topic_id)')
  await db.$client.execute('CREATE TABLE IF NOT EXISTS topic_documents (id TEXT PRIMARY KEY, topic_id TEXT NOT NULL, doc_id TEXT NOT NULL, title TEXT NOT NULL, source_url TEXT, snippet TEXT, recall_count INTEGER NOT NULL DEFAULT 1, last_recalled_at INTEGER NOT NULL, score REAL, is_removed INTEGER NOT NULL DEFAULT 0, created_at INTEGER NOT NULL)')
  await db.$client.execute('CREATE TABLE IF NOT EXISTS message_feedbacks (id TEXT PRIMARY KEY, chat_id TEXT NOT NULL, message_id TEXT NOT NULL, is_favorite INTEGER NOT NULL DEFAULT 0, suggestion_text TEXT, created_at INTEGER NOT NULL)')
})
