// Settings › Agents: suspending an agent goes through a dialog of the design
// system (no native prompt), with a validated reason, cancel, loading and
// error states, and the same backend call as before.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { SUSPENSION_REASON_MAX, suspensionReasonError } from '../src/lib/agent.ts'

const admin = readFileSync(new URL('../src/components/AgentAdminPanel.tsx', import.meta.url), 'utf8')
const dialog = admin.slice(admin.indexOf('function SuspendAgentDialog'), admin.indexOf('/** A readable line'))

test('a suspension reason is required, bounded by the API limit and free of control characters', () => {
  assert.equal(SUSPENSION_REASON_MAX, 255)
  assert.match(suspensionReasonError(''), /motif/)
  assert.match(suspensionReasonError('   ab   '), /3 caractères/)
  assert.equal(suspensionReasonError('  Revue de sécurité  '), null)
  assert.equal(suspensionReasonError('x'.repeat(255)), null)
  assert.match(suspensionReasonError('x'.repeat(256)), /255/)
  assert.match(suspensionReasonError('Motif\u0007caché'), /non autorisés/)
  assert.match(suspensionReasonError('Ligne 1\nLigne 2'), /non autorisés/)
})

test('no native prompt: suspending opens the dialog, reactivating stays one click', () => {
  assert.doesNotMatch(admin, /\bprompt\(|window\.confirm|\balert\(/)
  assert.match(admin, /onClick=\{\(\) => setSuspending\(a\)\}>Suspendre</)
  assert.match(admin, /onClick=\{\(\) => reactivate\(a\)\}>Réactiver</)
  assert.match(admin, /\{suspending && \(\s*<SuspendAgentDialog/)
})

test('the dialog is an accessible modal of the design system', () => {
  assert.match(dialog, /className="modal-overlay"/)
  assert.match(dialog, /className="modal-card"[^>]*role="dialog" aria-modal="true" aria-labelledby="suspend-agent-title"/)
  assert.match(dialog, /id="suspend-agent-title"/)
  assert.match(dialog, /htmlFor="suspend-reason"/)
  assert.match(dialog, /aria-invalid=\{touched && Boolean\(invalid\)\}/)
  assert.match(dialog, /maxLength=\{SUSPENSION_REASON_MAX\}/)
  assert.match(dialog, /fieldRef\.current\?\.focus\(\)/)
})

test('cancel, Escape and the overlay close it - except while the request runs', () => {
  assert.match(dialog, />Annuler</)
  assert.match(dialog, /event\.key === 'Escape' && !busy/)
  assert.match(dialog, /onClick=\{busy \? undefined : onClose\}/)
  assert.match(dialog, /disabled=\{busy\}>Annuler/)
  assert.match(dialog, /\{!busy && \(\s*<button type="button" className="modal-close"/)
})

test('it validates before sending, shows loading and errors, and calls the same endpoint', () => {
  assert.match(dialog, /if \(invalid \|\| busy\) return/)
  assert.match(dialog, /await adminSetAgentStatus\(agent\.user_id, 'suspended', reason\.trim\(\)\)/)
  assert.match(dialog, /busy \? 'Suspension…'/)
  assert.match(dialog, /\{error && <div className="error-banner" role="alert">/)
  assert.match(dialog, /catch \(err\) \{\s*setError\(/, 'a refused request keeps the dialog open with the message')
  const api = readFileSync(new URL('../src/api/agents.ts', import.meta.url), 'utf8')
  assert.match(api, /api\.post<AdminAgent>\(`\/admin\/agents\/\$\{encodeURIComponent\(userId\)\}\/status`, \{ status, reason: reason \|\| null \}\)/)
})
