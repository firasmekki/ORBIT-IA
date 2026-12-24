// Reading /api/chat/stream (server-sent events): the steps of the turn and
// the answer as the model writes it, then the final, verified answer - which
// replaces that provisional text (backend app/routers/chat.py::chat_stream).

export type ChatStreamEvent =
  | { type: 'stage'; label: string }
  | { type: 'delta'; text: string }
  | { type: 'done'; response: unknown }
  | { type: 'error'; status: number; detail: string }

/** The complete events at the start of `buffer`, and what is left of it (the
 * beginning of an event still arriving). Comments (": ok") carry no data. */
export function takeEvents(buffer: string): { events: ChatStreamEvent[]; rest: string } {
  const blocks = buffer.replace(/\r\n/g, '\n').split('\n\n')
  const rest = blocks.pop() ?? ''
  const events: ChatStreamEvent[] = []
  for (const block of blocks) {
    const data = block
      .split('\n')
      .filter((line) => line.startsWith('data:'))
      .map((line) => line.slice(5).trimStart())
      .join('\n')
    if (!data) continue
    try {
      events.push(JSON.parse(data) as ChatStreamEvent)
    } catch {
      // a malformed event is skipped; the final "done" still carries the answer
    }
  }
  return { events, rest }
}

export async function readEventStream(
  body: ReadableStream<Uint8Array>,
  onEvent: (event: ChatStreamEvent) => void,
): Promise<void> {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    buffer += done ? decoder.decode() : decoder.decode(value, { stream: true })
    const { events, rest } = takeEvents(done ? `${buffer}\n\n` : buffer)
    buffer = rest
    events.forEach(onEvent)
    if (done) return
  }
}

/** What the chat shows while a turn runs: the current step, then the answer
 * as it is written. */
export interface ChatProgress {
  stage: string | null
  text: string
}

export const NO_PROGRESS: ChatProgress = { stage: null, text: '' }

export function applyProgress(progress: ChatProgress, event: ChatStreamEvent): ChatProgress {
  if (event.type === 'stage') return { ...progress, stage: event.label }
  if (event.type === 'delta') return { ...progress, text: progress.text + event.text }
  return progress
}
