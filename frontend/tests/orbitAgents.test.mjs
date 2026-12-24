// ORBIT Agents in the interface: "Mon Agent" (route, sidebar, tabs, states),
// approvals only through explicit buttons, no invented data, and the
// Director's control center in Settings › Agents.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  MEMORY_CATEGORY_LABELS,
  MISSION_STATUS,
  canApprove,
  canCancel,
  initials,
  isActiveMission,
  newIdempotencyKey,
} from '../src/lib/agent.ts'

const source = (path) => readFileSync(new URL(path, import.meta.url), 'utf8')
const page = source('../src/pages/AgentPage.tsx')
const api = source('../src/api/agents.ts')
const admin = source('../src/components/AgentAdminPanel.tsx')

test('Mon Agent is a route of the existing app and an entry of the existing sidebar', () => {
  assert.match(source('../src/App.tsx'), /<Route path="\/agent" element=\{<AgentPage \/>\} \/>/)
  assert.match(source('../src/lib/navigation.ts'), /\{ to: '\/agent', label: 'Mon Agent', icon: 'agent' \}/)
  for (const tab of ['#conversation', '#missions', '#memoire', '#processus', '#activite']) assert.ok(page.includes(`'${tab}'`), tab)
})

test('the agent talks through the existing chat endpoint, never a second chatbot', () => {
  assert.match(api, /api\.post<ChatResponse>\('\/chat', \{[\s\S]*?agent: true/)
  assert.doesNotMatch(api, /\/agents\/me\/chat|\/agent-chat/)
})

test('no personal call sends a user id; the Director routes are separate', () => {
  const personal = api.split('// --- Director control center')[0]
  assert.doesNotMatch(personal, /user_id|userId/)
  assert.match(api, /\/admin\/agents\/\$\{encodeURIComponent\(userId\)\}\/status/)
  assert.doesNotMatch(admin, /listMemories|getMission|memories\/|missions\//, 'the Director never reads personal content')
})

test('plans and memories are approved only by explicit owner buttons', () => {
  assert.match(page, /onApprove=\{\(\) => act\(\(\) => approveMission\(selected\.id\), '[^']+'\)\}/)
  assert.match(page, /canApprove\(mission\) && \(\s*<button type="button" className="btn btn-primary" onClick=\{onApprove\}/)
  assert.match(page, /onApprove=\{\(text, replaces\) => run\(\(\) => approveMemory\(m\.id/)
  assert.doesNotMatch(page, /useEffect\([^)]*approve/i, 'nothing approves on its own')
  assert.equal(canApprove({ status: 'draft' }), true)
  for (const status of ['queued', 'running', 'completed', 'failed', 'cancelled']) assert.equal(canApprove({ status }), false)
})

test('missions: double clicks plan once, active missions are followed, finished ones cannot be cancelled', () => {
  assert.match(page, /keyRef\.current \?\?= newIdempotencyKey\(\)/)
  assert.match(api, /'Idempotency-Key': idempotencyKey/)
  const a = newIdempotencyKey()
  const b = newIdempotencyKey()
  assert.ok(a !== b && a.length <= 80 && a.startsWith('mission-'))
  assert.equal(isActiveMission({ status: 'queued' }), true)
  assert.equal(isActiveMission({ status: 'completed' }), false)
  assert.equal(canCancel({ status: 'running', cancel_requested: false }), true)
  assert.equal(canCancel({ status: 'running', cancel_requested: true }), false)
  assert.equal(canCancel({ status: 'completed', cancel_requested: false }), false)
  assert.deepEqual(Object.keys(MISSION_STATUS).sort(), ['cancelled', 'completed', 'draft', 'failed', 'queued', 'running'])
})

test('loading, error and empty states exist, and nothing is sample data', () => {
  assert.match(page, /className="centered-spinner"/)
  assert.match(page, /Réessayer/)
  for (const empty of ['Aucune mission pour le moment.', 'Aucune activité pour le moment.', 'Aucune mémoire active.']) {
    assert.ok(page.includes(empty), empty)
  }
  assert.doesNotMatch(page, /Math\.random|faker|lorem ipsum|\b(SAMPLE|MOCK|DEMO|FAKE)_[A-Z]/)
})

test('labels cover every memory category and initials fall back sensibly', () => {
  assert.deepEqual(Object.keys(MEMORY_CATEGORY_LABELS).sort(), [
    'instructions', 'preferences', 'professional_context', 'project_context', 'validated_workflows', 'work_knowledge',
  ])
  assert.equal(initials('Claire Dubois'), 'CD')
  assert.equal(initials('   '), 'IA')
})

test('Settings › Agents exists for the Director only', () => {
  const settings = source('../src/pages/SettingsPage.tsx')
  assert.match(settings, /const AGENTS_HASH = '#agents'/)
  assert.match(settings, /const agentsTab = director && wantsAgents/)
  assert.match(settings, /\{agentsTab\s*\? <div role="tabpanel" id="settings-panel-agents"[^>]*><AgentAdminPanel \/>/)
  assert.match(admin, /aucune règle ne peut accorder davantage/)
})
