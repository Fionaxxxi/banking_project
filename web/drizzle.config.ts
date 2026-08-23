import { defineConfig } from 'drizzle-kit'

const databaseUrl = process.env.TURSO_DATABASE_URL || 'file:.data/sqlite.db'
const isLocalSqlite = databaseUrl.startsWith('file:')

export default defineConfig({
  dialect: isLocalSqlite ? 'sqlite' : 'turso',
  schema: './server/database/schema.ts',
  out: './server/database/migrations',
  dbCredentials: {
    url: databaseUrl,
    ...(isLocalSqlite ? {} : { authToken: process.env.TURSO_AUTH_TOKEN })
  }
})
