// The integrated shell: three sidebar groups, what each role sees, page
// titles, theme resolution, the missions filters/progress of Mon Agent and
// the Director's governance audit (no personal content).
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { activeGroup, navigationFor, pageTitle, parseClosedGroups } from '../src/lib/navigation.ts'
import { readThemeChoice, resolveTheme } from '../src/lib/theme.ts'
import { MISSION_GROUPS, missionGroup, missionProgress } from '../src/lib/agent.ts'

const source = (path) => readFileSync(new URL(path, import.meta.url), 'utf8')
const paths = (groups) => groups.flatMap((g) => g.items.map((i) => i.to))

test('a director sees the three groups in order, each page exactly once', () => {
  const groups = navigationFor('DIRECTOR')
  assert.deepEqual(groups.map((g) => g.id), ['workspace', 'assistance', 'direction'])
  assert.deepEqual(groups[0].items.map((i) => i.label), ['Tableau de bord', 'Documents', 'Connectivité'])
  assert.deepEqual(groups[1].items.map((i) => i.label), ['Assistant IA', 'Mon Agent'])
  assert.deepEqual(groups[2].items.map((i) => i.label), ['Utilisateurs', 'Permissions', 'Alertes', "Journal d'audit", 'Paramètres'])
  const all = paths(groups)
  assert.equal(new Set(all).size, all.length)
  assert.equal(groups[1].accent, true, 'the AI group is set apart')
})

test('other roles have no Direction group and still reach Settings, the assistant and their agent', () => {
  for (const role of ['EMPLOYEE', 'HR', 'ACCOUNTANT', 'DEVELOPER']) {
    const groups = navigationFor(role)
    assert.deepEqual(groups.map((g) => g.id), ['workspace', 'assistance'], role)
    const all = paths(groups)
    for (const hidden of ['/admin', '/permissions', '/alerts', '/audit']) assert.ok(!all.includes(hidden), `${role} ${hidden}`)
    for (const shown of ['/', '/documents', '/connectivity', '/chat', '/agent', '/settings']) assert.ok(all.includes(shown), `${role} ${shown}`)
  }
})

test('every sidebar route is declared in the router, director pages behind RequireRole', () => {
  const app = source('../src/App.tsx')
  for (const to of paths(navigationFor('DIRECTOR'))) assert.ok(app.includes(`path="${to}"`), to)
  for (const to of ['/admin', '/permissions', '/alerts', '/audit']) {
    assert.match(app, new RegExp(`path="${to}"\\s+element=\\{\\s*<RequireRole role="DIRECTOR">`), to)
  }
})

test('breadcrumbs and the open group follow the current page', () => {
  assert.deepEqual(pageTitle('/agent', 'EMPLOYEE'), ['Assistance intelligente', 'Mon Agent'])
  assert.deepEqual(pageTitle('/settings', 'DIRECTOR'), ['Direction', 'Paramètres'])
  assert.deepEqual(pageTitle('/settings', 'EMPLOYEE'), ['Espace de travail', 'Paramètres'])
  assert.deepEqual(pageTitle('/profile', 'EMPLOYEE'), ['Compte', 'Mon profil'])
  assert.deepEqual(pageTitle('/nowhere'), ['ORBIT AI', ''])
  assert.equal(activeGroup('/audit', 'DIRECTOR'), 'direction')
  assert.equal(activeGroup('/audit', 'EMPLOYEE'), null)
  assert.equal(activeGroup('/chat', 'EMPLOYEE'), 'assistance')
})

test('closed groups survive bad storage values', () => {
  assert.deepEqual([...parseClosedGroups('["direction"]')], ['direction'])
  assert.equal(parseClosedGroups('not json').size, 0)
  assert.equal(parseClosedGroups('{"a":1}').size, 0)
  assert.deepEqual([...parseClosedGroups('["workspace", 3]')], ['workspace'])
  assert.equal(parseClosedGroups(null).size, 0)
})

test('the sidebar is collapsible with tooltips, groups fold, and the theme menu has three choices', () => {
  const layout = source('../src/layout/AppLayout.tsx')
  assert.match(layout, /aria-expanded=\{open\}/)
  assert.match(layout, /nav-group-accent/)
  assert.match(layout, /data-tooltip=\{collapsed \? item\.label : undefined\}/)
  for (const label of ['Clair', 'Sombre', 'Système']) assert.ok(layout.includes(label), label)
})

test('theme: stored choice wins, otherwise the system decides', () => {
  assert.equal(readThemeChoice('dark'), 'dark')
  assert.equal(readThemeChoice('light'), 'light')
  assert.equal(readThemeChoice(null), 'system')
  assert.equal(readThemeChoice('<script>'), 'system')
  assert.equal(resolveTheme('system', true), 'dark')
  assert.equal(resolveTheme('system', false), 'light')
  assert.equal(resolveTheme('light', true), 'light')
  const html = source('../index.html')
  assert.match(html, /orbitia_theme/, 'the stored theme is applied before React starts')
  const css = source('../src/index.css')
  assert.match(css, /:root\[data-theme='dark'\] \{/)
  for (const token of ['--sidebar-bg', '--sidebar-text', '--sidebar-active', '--surface-subtle', '--overlay']) {
    assert.match(css, new RegExp(`${token}:`), token)
  }
})

test('mission filters cover every status, and progress only reflects recorded facts', () => {
  assert.deepEqual(MISSION_GROUPS.map((g) => g.value), ['all', 'review', 'active', 'done', 'failed'])
  assert.equal(missionGroup('draft'), 'review')
  assert.equal(missionGroup('queued'), 'active')
  assert.equal(missionGroup('running'), 'active')
  assert.equal(missionGroup('completed'), 'done')
  assert.equal(missionGroup('failed'), 'failed')
  assert.equal(missionGroup('cancelled'), 'failed')

  // Each phase comes from the event the backend recorded (approved_at being the
  // stored approval time) - nothing is inferred from the status any more.
  const ev = (...kinds) => kinds.map((kind) => ({ kind, detail: {}, created_at: '' }))
  const states = (m) => missionProgress(m).map((s) => s.state)
  assert.deepEqual(states({ status: 'draft', events: ev('planned'), approved_at: null }), ['done', 'current', 'todo', 'todo', 'todo'])
  assert.deepEqual(states({ status: 'queued', events: ev('planned', 'approved'), approved_at: '2026-12-01T10:00:00Z' }), ['done', 'done', 'current', 'todo', 'todo'])
  assert.deepEqual(
    states({ status: 'running', events: ev('planned', 'approved', 'started'), approved_at: '2026-12-01T10:00:00Z' }),
    ['done', 'done', 'done', 'current', 'todo'],
  )
  assert.deepEqual(
    states({ status: 'completed', events: ev('planned', 'approved', 'started', 'sources_retrieved', 'completed'), approved_at: '2026-12-01T10:00:00Z' }),
    ['done', 'done', 'done', 'done', 'done'],
  )
  // a "completed" status without its recorded events no longer shows phases as done
  assert.deepEqual(states({ status: 'completed', events: null, approved_at: '2026-12-01T10:00:00Z' }), ['todo', 'done', 'todo', 'todo', 'todo'])
  assert.deepEqual(states({ status: 'cancelled', events: ev('planned', 'cancelled'), approved_at: null }), ['done', 'error', 'todo', 'todo', 'todo'])
  assert.deepEqual(states({ status: 'failed', events: ev('planned', 'approved', 'started', 'failed'), approved_at: '2026-12-01T10:00:00Z' }), ['done', 'done', 'done', 'error', 'todo'])
})

test("the Director center has its sections and reads only governance data", () => {
  const admin = source('../src/components/AgentAdminPanel.tsx')
  for (const label of ["Vue d'ensemble", 'Agents', 'Compétences', 'Audit']) assert.ok(admin.includes(`label: '${label}'`) || admin.includes(`label: "${label}"`), label)
  assert.match(admin, /adminAgentAudit\(\)/)
  assert.match(admin, /'all', 'active', 'suspended', 'not_created'/)
  assert.doesNotMatch(admin, /listMemories|listMissions|getMission|sendAgentMessage/)
  const api = source('../src/api/agents.ts')
  assert.match(api, /api\.get<AgentAuditEvent\[\]>\('\/admin\/agents\/audit'\)/)
})
