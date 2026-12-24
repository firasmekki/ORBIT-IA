// Mon Agent > Missions: sources verified vs consulted, an honest plan, a
// history from the recorded events only, a readable report and list.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  durationSinceApproval,
  executionDuration,
  formatDuration,
  groupSources,
  missionTimeline,
  planStepStates,
  presentReport,
  requestExcerpt,
} from '../src/lib/agent.ts'

const page = readFileSync(new URL('../src/pages/AgentPage.tsx', import.meta.url), 'utf8')
const detail = page.slice(page.indexOf('function MissionDetail'), page.indexOf('// --- B3: memory'))
const at = (s) => `2026-12-22T09:00:${String(s).padStart(2, '0')}Z`
const SOURCES = [
  { ref: 1, title: 'Rapport annuel RH - climat social', document_id: 'a', page: null, relative_path: null, status: 'consulted' },
  { ref: 2, title: 'Procédure de recrutement', document_id: 'b', page: null, relative_path: null, status: 'verified' },
  { ref: 3, title: 'Politique de congés', document_id: 'c', page: null, relative_path: null, status: 'verified' },
  { ref: 4, title: "Guide d'onboarding", document_id: 'd', page: null, relative_path: null, status: 'consulted' },
  { ref: 5, title: "Charte de l'entreprise", document_id: 'e', page: null, relative_path: null, status: 'consulted' },
]
const EVENTS = [
  { kind: 'planned', detail: { steps: 6 }, created_at: at(0) },
  { kind: 'approved', detail: {}, created_at: at(10) },
  { kind: 'started', detail: { attempt: 1 }, created_at: at(12) },
  { kind: 'sources_retrieved', detail: { count: 5 }, created_at: at(14) },
  { kind: 'completed', detail: { sources_count: 5, verified_refs: [2, 3], unverified_refs: [], unknown_refs: [] }, created_at: at(59) },
]

test('Test A: five retrieved, two verified - shown apart, with their own numbers', () => {
  const g = groupSources({ sources: SOURCES, events: EVENTS })
  assert.equal(g.checked, true)
  assert.deepEqual(g.verified.map((s) => `[${s.ref}] ${s.title}`), ['[2] Procédure de recrutement', '[3] Politique de congés'])
  assert.deepEqual(g.consulted.map((s) => s.ref), [1, 4, 5])
  assert.deepEqual(g.unverified, [])
})

test('Test B: an unbacked or unknown citation is never confirmed', () => {
  const sources = SOURCES.map((s) => (s.ref === 4 ? { ...s, status: 'cited_unverified' } : s))
  const events = [...EVENTS.slice(0, 4), { ...EVENTS[4], detail: { ...EVENTS[4].detail, unverified_refs: [4], unknown_refs: [9] } }]
  const g = groupSources({ sources, events })
  assert.deepEqual(g.verified.map((s) => s.ref), [2, 3])
  assert.deepEqual(g.unverified.map((s) => s.ref), [4])
  assert.deepEqual(g.unknownRefs, [9])
  // a mission from before the check: nothing is presented as verified
  const legacy = groupSources({ sources: SOURCES.map(({ ref: _ref, status: _status, ...rest }) => rest), events: EVENTS.slice(0, 4) })
  assert.equal(legacy.checked, false)
  assert.deepEqual(legacy.verified, [])
  assert.deepEqual(legacy.consulted.map((s) => s.ref), [1, 2, 3, 4, 5])
})

test('the detail separates « Sources utilisées et vérifiées » from « Documents consultés »', () => {
  assert.match(detail, /Sources utilisées et vérifiées/)
  assert.match(detail, /Documents consultés, non cités/)
  assert.match(detail, /Citées mais non vérifiées/)
  assert.match(detail, /Références sans document correspondant/)
  assert.match(detail, /Mission antérieure à la vérification des sources/)
  assert.doesNotMatch(detail, /mission\.sources\.map/, 'the sources are never listed raw any more')
})

test('Test D: the history comes from the recorded events and their real times', () => {
  const timeline = missionTimeline({ created_at: at(0), events: EVENTS })
  assert.deepEqual(timeline.map((e) => e.label), [
    'Mission créée', 'Plan proposé', 'Plan approuvé', 'Exécution démarrée', 'Documents récupérés', 'Résultat produit'])
  assert.equal(timeline[4].detail, '5 documents')
  assert.equal(timeline[5].detail, '2 sources vérifiées')
  assert.equal(executionDuration({ events: EVENTS }), 47_000)
  assert.equal(formatDuration(47_000), '47 s')
  assert.equal(formatDuration(125_000), '2 min 05 s')
  assert.equal(executionDuration({ events: EVENTS.slice(0, 4) }), null, 'no end event: no duration, never an estimate')
  assert.equal(durationSinceApproval({ approved_at: at(10), finished_at: at(59) }), 49_000)
  assert.equal(durationSinceApproval({ approved_at: null, finished_at: at(59) }), null)
  // a retried mission: the duration is the last attempt's
  const retried = [...EVENTS.slice(0, 3), { kind: 'retry_scheduled', detail: {}, created_at: at(20) },
    { kind: 'started', detail: { attempt: 2 }, created_at: at(30) }, { kind: 'completed', detail: {}, created_at: at(40) }]
  assert.equal(executionDuration({ events: retried }), 10_000)
  assert.equal(missionTimeline({ created_at: at(0), events: retried })[5].detail, 'tentative 2')
})

test('each plan step shows the state the backend recorded for it (last attempt only)', () => {
  const plan = [{ title: 'Recrutement', skill_id: 'workflow_analysis', description: 'a' },
    { title: 'Congés', skill_id: 'hr_process_analysis', description: 'b' }, { title: 'Rapport', skill_id: 'task_management', description: 'c' }]
  const ev = (kind, detail = {}, s = 0) => ({ kind, detail, created_at: at(s) })
  // a mission from before step-by-step execution: no state is invented
  assert.equal(planStepStates({ plan, status: 'completed', events: EVENTS }), null)
  const running = [ev('planned'), ev('approved'), ev('started'),
    ev('step_started', { index: 1 }), ev('step_completed', { index: 1, mode: 'documents', refs: [1, 2], notes: '- 4 semaines [1]' }),
    ev('step_started', { index: 2 })]
  assert.deepEqual(planStepStates({ plan, status: 'running', events: running }).map((x) => x.state), ['done', 'current', 'todo'])
  const step1 = planStepStates({ plan, status: 'running', events: running })[0]
  assert.deepEqual([step1.mode, step1.refs, step1.notes], ['documents', [1, 2], '- 4 semaines [1]'])
  // a retry restarts from step 1: the earlier attempt's steps do not count
  const retried = [...running, ev('retry_scheduled'), ev('started', { attempt: 2 })]
  assert.deepEqual(planStepStates({ plan, status: 'running', events: retried }).map((x) => x.state), ['todo', 'todo', 'todo'])
  const done = [...running, ev('step_completed', { index: 2, mode: 'documents', refs: [3], notes: '' }),
    ev('step_started', { index: 3 }), ev('step_completed', { index: 3, mode: 'synthesis', refs: [], notes: '' }), ev('completed')]
  assert.deepEqual(planStepStates({ plan, status: 'completed', events: done }).map((x) => `${x.state}:${x.mode}`),
    ['done:documents', 'done:documents', 'done:synthesis'])
  const labels = missionTimeline({ created_at: at(0), events: done }).map((e) => `${e.label}${e.detail ? ' · ' + e.detail : ''}`)
  assert.ok(labels.includes('Étape terminée · n° 1 · 2 extraits'))
  assert.ok(labels.includes('Étape terminée · n° 3 · intégrée à la synthèse'))
})

test('the detail explains the step-by-step execution and keeps the old wording for old missions', () => {
  assert.match(detail, /<h3 className="agent-h3">Plan de traitement<\/h3>/)
  assert.match(detail, /exécute ce plan étape par étape/)
  assert.match(detail, /Mission antérieure à l'exécution étape par étape/)
  assert.match(detail, /Notes de l'étape/)
  assert.match(detail, /aria-label="Étapes enregistrées par le serveur"/)
})

test('the result comes before the secondary action, and machine wording is removed only', () => {
  const result = detail.indexOf('<h3 className="agent-h3">Résultat</h3>')
  const save = detail.indexOf('Enregistrer comme processus')
  const timeline = detail.indexOf('Chronologie')
  assert.ok(result > 0 && save > result && timeline > save)
  assert.match(detail, /<MarkdownMessage content=\{presentReport\(mission\.result\)\} \/>/)
  const report = '### 2. Congés\n- 25 jours [3].\n- 2 jours de RTT par trimestre [3] (calcul : soit 8 jours par an).\n\n**Fin du rapport**\nToutes les informations sont tirées exclusivement des extraits numérotés fournis.'
  const shown = presentReport(report)
  assert.ok(!/fin du rapport/i.test(shown) && !/extraits numérotés/.test(shown))
  assert.match(shown, /tirées exclusivement des documents sources cités\./)
  for (const fact of ['25 jours [3]', '2 jours de RTT par trimestre [3] (calcul : soit 8 jours par an)']) assert.ok(shown.includes(fact), fact)
})

test('the request is folded with an explicit control; the header shows real dates only', () => {
  assert.match(detail, /Voir la demande complète/)
  assert.match(detail, /aria-expanded=\{requestOpen\}/)
  assert.match(detail, /\{mission\.approved_at && <div><dt>Approuvée<\/dt>/)
  assert.match(detail, /\{running !== null && <div><dt>Exécution<\/dt>/)
})

test('the list tells missions apart: date, excerpt and duration', () => {
  assert.equal(requestExcerpt('À partir des documents RH disponibles,\n prépare   une synthèse', 200), 'À partir des documents RH disponibles, prépare une synthèse')
  assert.equal(requestExcerpt('x'.repeat(300), 20).length, 20)
  const list = page.slice(page.indexOf('shown.map((m) => {'), page.indexOf('<div className="agent-split-main"'))
  assert.match(list, /formatDate\(m\.created_at\)/)
  assert.match(list, /requestExcerpt\(m\.request\)/)
  assert.match(list, /durationSinceApproval\(m\)/)
  assert.match(list, /title="De l'approbation à la fin, attente comprise"/)
})

test('mobile: every tab visible, the detail brought into view, a way back to the list', () => {
  const css = readFileSync(new URL('../src/index.css', import.meta.url), 'utf8')
  assert.match(css, /\.agent-tabs \{ display: grid; grid-template-columns: repeat\(3, minmax\(0, 1fr\)\)/)
  assert.match(page, /reveal\(detailRef\)/)
  assert.match(detail, /Liste des missions/)
})

test('a step that only re-read excerpts is said so; older missions show no count', () => {
  const plan = [{ title: 'A', skill_id: 'document_analysis', description: 'a' }, { title: 'B', skill_id: 'reporting', description: 'b' }]
  const ev = (kind, detail = {}) => ({ kind, detail, created_at: at(0) })
  const events = [ev('started'), ev('step_completed', { index: 1, mode: 'documents', refs: [1, 2], new_refs: 2, notes: '- x [1]' }),
    ev('step_completed', { index: 2, mode: 'documents', refs: [1, 2], new_refs: 0, notes: '' }), ev('completed')]
  assert.deepEqual(planStepStates({ plan, status: 'completed', events }).map((s) => s.newRefs), [2, 0])
  const older = [ev('started'), ev('step_completed', { index: 1, mode: 'documents', refs: [1], notes: '' })]
  assert.equal(planStepStates({ plan, status: 'running', events: older })[0].newRefs, null)
  assert.match(detail, /s\.newRefs === 0 \? ' déjà lu'/)
})
