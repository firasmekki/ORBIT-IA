// UI redesign: document status groups and file kinds, audit CSV export (read
// only, safe in a spreadsheet), dashboard activity, and the shell's contract
// (navigation groups, one icon set, design tokens).
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { countByStatus, fileExtension, fileKind, statusGroup } from '../src/lib/documentStatus.ts'
import { auditCsv, csvCell, searchAudit } from '../src/lib/auditExport.ts'
import { dailyActivity, relativeDate } from '../src/lib/dashboard.ts'

const source = (path) => readFileSync(new URL(path, import.meta.url), 'utf8')

test('every indexing state falls in exactly one of the three groups shown', () => {
  assert.equal(statusGroup('indexed'), 'indexed')
  for (const s of ['queued', 'extracting', 'indexing']) assert.equal(statusGroup(s), 'processing')
  for (const s of ['failed', 'error', 'unknown-state']) assert.equal(statusGroup(s), 'failed')
  assert.deepEqual(countByStatus([{ status: 'indexed' }, { status: 'indexing' }, { status: 'failed' }, { status: 'indexed' }]), {
    indexed: 2, processing: 1, failed: 1,
  })
})

test('file type tiles read the extension, whatever its case', () => {
  assert.equal(fileExtension('projets/Rapport 2025.PDF'), 'PDF')
  assert.equal(fileExtension('sans-extension'), 'FICHIER')
  assert.equal(fileExtension('.env'), 'FICHIER')
  assert.equal(fileKind('budget.XLSX'), 'sheet')
  assert.equal(fileKind('scan.jpeg'), 'image')
  assert.equal(fileKind('note.md'), 'text')
  assert.equal(fileKind(null), 'other')
})

test('the audit CSV quotes what must be quoted and is never run as a formula', () => {
  assert.equal(csvCell('simple'), 'simple')
  assert.equal(csvCell('a,b'), '"a,b"')
  assert.equal(csvCell('il a dit "non"'), '"il a dit ""non"""')
  assert.equal(csvCell('=HYPERLINK("http://x")'), '"\'=HYPERLINK(""http://x"")"')
  assert.equal(csvCell('+33 6'), "'+33 6")
  assert.equal(csvCell(null), '')
  const rows = [{ id: 'a1', created_at: '2026-12-21T10:00:00', username: 'rh', role: 'HR', action: 'DOCUMENT_READ',
                  resource_type: 'document', resource_id: 'd1', decision: 'DENY', reason: 'role HR has no access to department FINANCE' }]
  const csv = auditCsv(rows)
  assert.ok(csv.startsWith('﻿horodatage,utilisateur,role,action'))
  assert.match(csv, /\r\n2026-12-21T10:00:00,rh,HR,DOCUMENT_READ,document,d1,DENY,role HR has no access to department FINANCE,a1$/)
})

test('the audit search looks at user, action, resource and reason', () => {
  const rows = [
    { id: '1', created_at: '', username: 'rh', role: 'HR', action: 'LOGIN', resource_type: null, resource_id: null, decision: 'ALLOW', reason: null },
    { id: '2', created_at: '', username: 'directeur', role: 'DIRECTOR', action: 'WEB_SEARCH', resource_type: 'web', resource_id: 'searxng', decision: 'ALLOW', reason: 'ok' },
  ]
  assert.deepEqual(searchAudit(rows, 'web').map((r) => r.id), ['2'])
  assert.deepEqual(searchAudit(rows, '  RH ').map((r) => r.id), ['1'])
  assert.equal(searchAudit(rows, '').length, 2)
})

test('the audit page only reads the log: export, search, no write call', () => {
  const page = source('../src/pages/AuditLogsPage.tsx')
  assert.match(page, /auditCsv\(shown\)/)
  assert.doesNotMatch(page, /api\.(post|put|patch|delete)|deleteAudit|updateAudit/)
})

test('dashboard activity counts conversations per day over two weeks', () => {
  const now = new Date(2026, 11, 21, 15, 0)
  const days = dailyActivity(
    [
      { created_at: new Date(2026, 11, 21, 9).toISOString() },
      { created_at: new Date(2026, 11, 21, 10).toISOString() },
      { created_at: new Date(2026, 11, 20, 23).toISOString() },
      { created_at: new Date(2026, 10, 1).toISOString() }, // too old
    ],
    now,
  )
  assert.equal(days.length, 14)
  assert.equal(days.at(-1).count, 2)
  assert.equal(days.at(-2).count, 1)
  assert.equal(days.reduce((s, d) => s + d.count, 0), 3)
  assert.equal(relativeDate(new Date(now.getTime() - 3_600_000).toISOString(), now.getTime()), "Aujourd'hui")
  assert.equal(relativeDate(new Date(now.getTime() - 3 * 86_400_000).toISOString(), now.getTime()), 'Il y a 3 jours')
})

test('the shell keeps every route, groups Direction for directors only, and uses one icon set', () => {
  const layout = source('../src/layout/AppLayout.tsx')
  const nav = source('../src/lib/navigation.ts')
  for (const route of ["'/'", "'/chat'", "'/documents'", "'/connectivity'", "'/admin'", "'/permissions'", "'/alerts'", "'/audit'", "'/settings'"]) {
    assert.ok(nav.includes(`to: ${route}`), route)
  }
  assert.match(nav, /if \(director\) groups\.push\(\{ id: 'direction'/)
  assert.match(layout, /const groups = navigationFor\(user\.role\)/)
  assert.match(layout, /data-tooltip=\{collapsed \? item\.label : undefined\}/)
  assert.match(layout, /mobile-open/)
  const icons = source('../src/components/Icons.tsx')
  assert.match(icons, /from 'lucide-react'/)
  assert.doesNotMatch(icons, /<svg/)
})

test('design tokens exist and colours are not re-invented in the shell', () => {
  const css = source('../src/index.css')
  for (const token of ['--bg', '--surface', '--text', '--accent', '--allow', '--deny', '--warn', '--info', '--radius', '--shadow', '--font-sans', '--space-4', '--sidebar-w']) {
    assert.match(css, new RegExp(`${token}:`), token)
  }
  assert.match(css, /@media \(prefers-reduced-motion: reduce\)/)
  assert.match(css, /@media \(max-width: 960px\)/)
})
