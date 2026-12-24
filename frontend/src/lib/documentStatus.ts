// The indexing state of a document, in the three groups the interface shows
// (Documents page filters, dashboard counts): searchable, still being read,
// or failed.
export type StatusGroup = 'indexed' | 'processing' | 'failed'

const PROCESSING = new Set(['queued', 'extracting', 'indexing'])

export function statusGroup(status: string): StatusGroup {
  if (status === 'indexed') return 'indexed'
  if (PROCESSING.has(status)) return 'processing'
  return 'failed'
}

export function countByStatus(documents: { status: string }[]): Record<StatusGroup, number> {
  const counts: Record<StatusGroup, number> = { indexed: 0, processing: 0, failed: 0 }
  for (const d of documents) counts[statusGroup(d.status)] += 1
  return counts
}

/** "Rapport 2025.PDF" -> "PDF"; no extension -> "FICHIER". */
export function fileExtension(filename: string | null | undefined): string {
  const base = (filename ?? '').split('/').pop() ?? ''
  const dot = base.lastIndexOf('.')
  return dot > 0 && dot < base.length - 1 ? base.slice(dot + 1).toUpperCase() : 'FICHIER'
}

/** A colour family per kind of file, for the type tile. */
export function fileKind(filename: string | null | undefined): 'pdf' | 'sheet' | 'doc' | 'image' | 'text' | 'other' {
  const ext = fileExtension(filename).toLowerCase()
  if (ext === 'pdf') return 'pdf'
  if (['xlsx', 'xls', 'xlsm', 'csv', 'ods'].includes(ext)) return 'sheet'
  if (['docx', 'doc', 'odt'].includes(ext)) return 'doc'
  if (['png', 'jpg', 'jpeg', 'webp', 'gif'].includes(ext)) return 'image'
  if (['txt', 'md'].includes(ext)) return 'text'
  return 'other'
}
