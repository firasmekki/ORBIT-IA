// The chat reads /api/chat/stream: steps, then the answer as it is written,
// then the final verified answer - and falls back to /api/chat on a server
// without the streaming endpoint.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { NO_PROGRESS, applyProgress, readEventStream, takeEvents } from '../src/lib/chatStream.ts'

const source = (path) => readFileSync(new URL(path, import.meta.url), 'utf8')

test('complete events are read, an incomplete one waits for the rest', () => {
  const { events, rest } = takeEvents(
    ': ok\n\nevent: stage\ndata: {"type":"stage","label":"Recherche sur Internet…"}\n\nevent: delta\ndata: {"type":"delta","te',
  )
  assert.deepEqual(events, [{ type: 'stage', label: 'Recherche sur Internet…' }])
  assert.equal(rest, 'event: delta\ndata: {"type":"delta","te')
})

test('a stream split anywhere, even inside a UTF-8 character, gives the same events', async () => {
  const text =
    ': ok\n\n' +
    'event: stage\ndata: {"type":"stage","label":"Rédaction de la réponse…"}\n\n' +
    'event: delta\ndata: {"type":"delta","text":"La norme é"}\n\n' +
    'event: done\ndata: {"type":"done","response":{"conversation_id":"c1","message":null}}\n\n'
  const bytes = new TextEncoder().encode(text)
  const body = new ReadableStream({
    start(controller) {
      for (let i = 0; i < bytes.length; i += 7) controller.enqueue(bytes.slice(i, i + 7))
      controller.close()
    },
  })
  const events = []
  await readEventStream(body, (event) => events.push(event))
  assert.deepEqual(events.map((e) => e.type), ['stage', 'delta', 'done'])
  assert.equal(events[1].text, 'La norme é')
})

test('progress shows the current step, then the answer as it is written', () => {
  let progress = applyProgress(NO_PROGRESS, { type: 'stage', label: 'Lecture des sources…' })
  progress = applyProgress(progress, { type: 'delta', text: 'ISO ' })
  progress = applyProgress(progress, { type: 'delta', text: '9001' })
  assert.deepEqual(progress, { stage: 'Lecture des sources…', text: 'ISO 9001' })
})

test('the chat streams its turns, falls back to /chat, and shows no provider name', () => {
  const endpoints = source('../src/api/endpoints.ts')
  assert.match(endpoints, /postStream\('\/chat\/stream'/)
  assert.match(endpoints, /err\.status === 404 \|\| err\.status === 405/)
  assert.match(endpoints, /api\.post<ChatResponse>\('\/chat', body\)/)
  const page = source('../src/pages/ChatPage.tsx')
  assert.match(page, /streamChatMessage\(/)
  assert.match(page, /className="stream-stage"/)
  assert.ok(!page.includes('via ${s.provider}'), 'the search engine behind a web source is an internal detail')
})
