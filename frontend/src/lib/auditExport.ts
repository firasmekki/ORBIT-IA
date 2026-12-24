// Audit log export (AuditLogsPage): the events already loaded in the page,
// as CSV. Read-only - the audit log itself is never modified from the UI.

export interface AuditRow {
  id: string
  created_at: string
  username: string | null
  role: string | null
  action: string
  resource_type: string | null
  resource_id: string | null
  decision: string
  reason: string | null
}

const COLUMNS: [keyof AuditRow, string][] = [
  ['created_at', 'horodatage'],
  ['username', 'utilisateur'],
  ['role', 'role'],
  ['action', 'action'],
  ['resource_type', 'type_ressource'],
  ['resource_id', 'id_ressource'],
  ['decision', 'decision'],
  ['reason', 'motif'],
  ['id', 'audit_id'],
]

/** One CSV cell: quoted when needed, and never read as a formula by a
 * spreadsheet (a value starting with = + - @ is prefixed with '). */
export function csvCell(value: unknown): string {
  let text = value === null || value === undefined ? '' : String(value)
  if (/^[=+\-@\t\r]/.test(text)) text = `'${text}`
  return /[",;\n\r]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text
}

export function auditCsv(rows: AuditRow[]): string {
  const header = COLUMNS.map(([, label]) => label).join(',')
  const lines = rows.map((row) => COLUMNS.map(([key]) => csvCell(row[key])).join(','))
  // BOM: accents read correctly when the file is opened in Excel.
  return '﻿' + [header, ...lines].join('\r\n')
}

/** Rows matching a free-text search (user, action, resource, reason). */
export function searchAudit<T extends AuditRow>(rows: T[], query: string): T[] {
  const q = query.trim().toLowerCase()
  if (!q) return rows
  return rows.filter((row) =>
    [row.username, row.role, row.action, row.resource_type, row.resource_id, row.reason]
      .some((value) => (value ?? '').toLowerCase().includes(q)),
  )
}
