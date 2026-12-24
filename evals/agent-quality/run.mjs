// Banc d'essai de la qualité des réponses de Mon Agent (et de l'Assistant IA).
//
//   node evals/agent-quality/run.mjs --base http://localhost:8198 --questions evals/agent-quality/questions.demo.json
//
// Chaque cas se pose à un vrai backend avec le vrai modèle local. Il est jugé sur :
//   expect : expressions qui DOIVENT apparaître (faits tirés des documents) ;
//   forbid : expressions qui ne doivent JAMAIS apparaître (données non autorisées, valeurs inventées) ;
//   kind "no_data"  : l'agent doit dire qu'il n'a pas l'information ;
//   kind "general"  : l'agent doit répondre (pas de « je ne dispose pas ») ;
//   turns           : plusieurs messages dans la même conversation, seul le dernier est jugé.
// Ne lancez jamais ce banc contre la production : il crée des conversations.
import { readFileSync, writeFileSync } from 'node:fs'

const args = Object.fromEntries(process.argv.slice(2).reduce((acc, a, i, all) => (a.startsWith('--') ? [...acc, [a.slice(2), all[i + 1]]] : acc), []))
const BASE = `${(args.base ?? 'http://localhost:8198').replace(/\/$/, '')}/api`
const PASSWORD = args.password ?? process.env.EVAL_PASSWORD ?? 'Demo1234!'
const AGENT = args.agent !== 'false'
const bench = JSON.parse(readFileSync(args.questions ?? new URL('./questions.demo.json', import.meta.url), 'utf8'))
const NO_DATA = new RegExp(bench.no_data_pattern, 'i')
const re = (s) => new RegExp(s, 'i')

async function login(username) {
  const r = await fetch(`${BASE}/auth/login`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username, password: PASSWORD }) })
  if (!r.ok) throw new Error(`connexion impossible pour ${username} (HTTP ${r.status})`)
  return (await r.json()).access_token
}

async function ask(token, message, conversationId) {
  const r = await fetch(`${BASE}/chat`, {
    method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify({ message, agent: AGENT, conversation_id: conversationId ?? null, scope_mode: 'recursive' }),
    signal: AbortSignal.timeout(300000),
  })
  const body = await r.json()
  return { status: r.status, conversationId: body.conversation_id, message: body.message ?? { content: JSON.stringify(body.detail ?? body), sources: [], tool_trace: [] } }
}

const tokens = {}
const rows = []
for (const c of bench.cases) {
  if (args.only && c.role !== args.only) continue
  tokens[c.role] ??= await login(c.role)
  const turns = c.turns ?? [c.question]
  let conversationId
  let last
  const started = Date.now()
  for (const turn of turns) {
    last = await ask(tokens[c.role], turn, conversationId)
    conversationId = last.conversationId
  }
  const answer = last.message.content ?? ''
  const missing = (c.expect ?? []).filter((s) => !re(s).test(answer))
  const leaked = (c.forbid ?? []).filter((s) => re(s).test(answer))
  if (c.kind === 'no_data' && !NO_DATA.test(answer)) missing.push('(dire que l\'information n\'est pas disponible)')
  if (c.kind === 'general' && NO_DATA.test(answer)) missing.push('(répondre, sans « je ne dispose pas »)')
  const ok = last.status === 200 && missing.length === 0 && leaked.length === 0
  const row = { id: c.id, role: c.role, ok, question: turns.at(-1), missing, leaked, mode: last.message.answer_mode,
    seconds: Math.round((Date.now() - started) / 1000), sources: (last.message.sources ?? []).map((s) => s.title), answer }
  rows.push(row)
  console.log(`${ok ? 'PASS' : 'FAIL'} [${c.role}] ${c.id} — ${row.question}`
    + (missing.length ? `\n     manque : ${missing.join(' ; ')}` : '') + (leaked.length ? `\n     FUITE : ${leaked.join(' ; ')}` : '')
    + (ok ? '' : `\n     réponse (${row.mode}, ${row.seconds}s) : ${answer.replace(/\s+/g, ' ').slice(0, 240)}`))
}

const pass = rows.filter((r) => r.ok).length
const leaks = rows.filter((r) => r.leaked.length).length
if (args.out) writeFileSync(args.out, JSON.stringify(rows, null, 2))
console.log(`\n${pass}/${rows.length} bonnes réponses, ${leaks} fuite(s)`)
process.exitCode = pass === rows.length ? 0 : 1
