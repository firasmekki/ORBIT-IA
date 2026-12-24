// Mon Agent › Conversation resumes the owner's agent conversations after a
// reload, through the existing conversation routes (one chat engine, one history).
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const source = (path) => readFileSync(new URL(path, import.meta.url), 'utf8')
const api = source('../src/api/agents.ts')
const page = source('../src/pages/AgentPage.tsx')
const chat = page.slice(page.indexOf('function AgentConversation'), page.indexOf('// --- B4: missions'))

test('the agent lists and opens its conversations through the existing owner-only routes', () => {
  assert.match(api, /listAgentConversations = \(\) => api\.get<ConversationSummary\[\]>\('\/conversations\?agent=true'\)/)
  assert.match(api, /getAgentConversation = \(id: string\) => api\.get<ConversationDetail>\(`\/conversations\/\$\{encodeURIComponent\(id\)\}`\)/)
  assert.doesNotMatch(api.split('// --- Director control center')[0], /user_id|userId/, 'no user id is ever sent')
  assert.doesNotMatch(api, /\/agents\/me\/conversations|\/agent-chat/, 'no second history')
})

test('after a reload the most recent agent conversation is restored', () => {
  assert.match(chat, /useEffect\(loadConversations, \[loadConversations\]\)/)
  assert.match(chat, /openConversation\(list\[0\]\?\.id\)/)
  assert.match(chat, /getAgentConversation\(id\)/)
  assert.match(chat, /setMessages\(detail\.messages\)/)
})

test('follow-ups go to the conversation on screen; a new one starts empty', () => {
  assert.match(chat, /await sendAgentMessage\(text, conversationId\)/)
  assert.match(chat, /setConversationId\(response\.conversation_id\)/)
  assert.match(chat, /if \(!id\) \{\s*setConversationId\(undefined\)\s*setMessages\(\[\]\)/)
  assert.match(chat, /<option value="">Nouvelle conversation<\/option>/)
  assert.match(chat, /onChange=\{\(e\) => openConversation\(e\.target\.value \|\| undefined\)\}/)
})

test('loading, error and empty states, and no stale answer overwrites the chosen conversation', () => {
  assert.match(chat, /role="status" aria-label="Chargement de la conversation"/)
  assert.match(chat, /\{!loading && loadError && \(/)
  assert.match(chat, /onClick=\{loadConversations\}>Réessayer/)
  assert.match(chat, /\{!loading && !loadError && messages\.length === 0 && \(/)
  assert.match(chat, /if \(wantedRef\.current !== id\) return/)
  assert.match(chat, /disabled=\{disabled \|\| sending \|\| loading \|\| !input\.trim\(\)\}/, 'no send while a conversation loads')
})
