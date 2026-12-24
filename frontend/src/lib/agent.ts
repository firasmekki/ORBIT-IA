// Labels and small rules of the "Mon Agent" page (pages/AgentPage.tsx), kept
// apart so they can be tested without a browser. Display only: every rule
// that matters (permissions, approvals, privacy) is enforced by the backend.
import type { AgentMission, MemoryCategory, MissionStatus } from '../api/agents'

export const MEMORY_CATEGORY_LABELS: Record<MemoryCategory, string> = {
  professional_context: 'Contexte professionnel',
  preferences: 'Préférences',
  work_knowledge: 'Connaissances de travail',
  validated_workflows: 'Processus validés',
  instructions: 'Consignes importantes',
  project_context: 'Contexte de projet',
}

export const MISSION_STATUS: Record<MissionStatus, { label: string; tone: 'neutral' | 'pending' | 'ok' | 'error' }> = {
  draft: { label: 'Plan à valider', tone: 'pending' },
  queued: { label: 'En attente', tone: 'neutral' },
  running: { label: 'En cours', tone: 'pending' },
  completed: { label: 'Terminée', tone: 'ok' },
  failed: { label: 'En échec', tone: 'error' },
  cancelled: { label: 'Annulée', tone: 'neutral' },
}

export const MISSION_ERRORS: Record<string, string> = {
  permissions_changed: 'Vos droits ont changé depuis la validation : la mission a été arrêtée.',
  agent_suspended: "Votre agent a été suspendu par l'administration.",
  service_unavailable: 'Le modèle IA ou le service de recherche est resté indisponible après plusieurs tentatives.',
  too_many_attempts: 'La mission a été interrompue trop de fois.',
}

export const UNAVAILABLE_REASONS: Record<string, string> = {
  permissions: 'Non incluse dans vos droits actuels',
  policy: "Restreinte par l'administration",
  catalogue: 'Désactivée dans le catalogue',
  agent_suspended: 'Agent suspendu',
}

export const SENSITIVITY_LABELS: Record<string, string> = {
  low: 'Sensibilité faible',
  internal: 'Données internes',
  confidential: 'Données confidentielles',
}

/** A mission still moving: the page refreshes it until it settles. */
export function isActiveMission(mission: Pick<AgentMission, 'status'>): boolean {
  return mission.status === 'queued' || mission.status === 'running'
}

/** Only a draft can be approved, only by its owner, only with this button. */
export function canApprove(mission: Pick<AgentMission, 'status'>): boolean {
  return mission.status === 'draft'
}

export function canCancel(mission: Pick<AgentMission, 'status' | 'cancel_requested'>): boolean {
  return ['draft', 'queued', 'running'].includes(mission.status) && !mission.cancel_requested
}

/** "Claire Dubois" -> "CD"; the agent's own name gives its avatar letters. */
export function initials(name: string): string {
  return (
    name
      .split(/\s+/)
      .filter(Boolean)
      .map((part) => part[0])
      .slice(0, 2)
      .join('')
      .toUpperCase() || 'IA'
  )
}

/** A key per user action, so a double click plans one mission, not two. */
export function newIdempotencyKey(): string {
  const random = typeof crypto !== 'undefined' && 'randomUUID' in crypto ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`
  return `mission-${random}`.slice(0, 80)
}

/** Filter groups of the missions list. */
export type MissionGroup = 'all' | 'review' | 'active' | 'done' | 'failed'
export const MISSION_GROUPS: { value: MissionGroup; label: string }[] = [
  { value: 'all', label: 'Toutes' },
  { value: 'review', label: 'À valider' },
  { value: 'active', label: 'En cours' },
  { value: 'done', label: 'Terminées' },
  { value: 'failed', label: 'Échec / annulées' },
]

export function missionGroup(status: MissionStatus): Exclude<MissionGroup, 'all'> {
  if (status === 'draft') return 'review'
  if (status === 'queued' || status === 'running') return 'active'
  if (status === 'completed') return 'done'
  return 'failed'
}

export type ProgressState = 'done' | 'current' | 'todo' | 'error'

// The backend runs a mission in ONE pass (one search in the authorised
// documents, then one answer by the local model): these are its real phases,
// each tied to the event the backend records - never the steps of the plan,
// which are not executed or tracked one by one.
const PHASES: { label: string; event: string }[] = [
  { label: 'Plan proposé', event: 'planned' },
  { label: 'Plan approuvé', event: 'approved' },
  { label: 'Exécution démarrée', event: 'started' },
  { label: 'Sources récupérées', event: 'sources_retrieved' },
  { label: 'Résultat produit', event: 'completed' },
]

/** The phases reached, from the recorded events only (approved_at is the
 * stored approval time). Nothing is inferred from the status: a phase
 * without its event is not shown as done. A failed or cancelled mission
 * marks the phase where it stopped. */
export function missionProgress(mission: Pick<AgentMission, 'status' | 'events' | 'approved_at'>): { label: string; state: ProgressState }[] {
  const kinds = new Set((mission.events ?? []).map((e) => e.kind))
  const reached = PHASES.map((p) => kinds.has(p.event) || (p.event === 'approved' && Boolean(mission.approved_at)))
  const ended = mission.status === 'failed' || mission.status === 'cancelled'
  const active = mission.status === 'draft' || mission.status === 'queued' || mission.status === 'running'
  const firstMissing = reached.indexOf(false)
  return PHASES.map(({ label }, i) => ({
    label,
    state: reached[i] ? 'done' : i === firstMissing ? (ended ? 'error' : active ? 'current' : 'todo') : 'todo',
  }))
}

export type StepState = {
  state: 'done' | 'current' | 'todo'
  mode?: 'documents' | 'synthesis'
  refs: number[]
  /** Excerpts no earlier step had read (null on missions before this count existed). */
  newRefs: number | null
  notes: string
}

/** Each plan step's state from the step events of the LAST attempt (a
 * retried mission starts again from step 1). null for a mission run before
 * step-by-step execution existed: its steps were never tracked. */
export function planStepStates(mission: Pick<AgentMission, 'plan' | 'events' | 'status'>): StepState[] | null {
  const events = mission.events ?? []
  if (!events.some((e) => e.kind === 'step_started' || e.kind === 'step_completed')) return null
  const lastStart = events.map((e) => e.kind).lastIndexOf('started')
  const attempt = events.slice(lastStart + 1)
  const done = new Map<number, Record<string, unknown>>()
  const started = new Set<number>()
  for (const e of attempt) {
    const index = Number(e.detail?.index)
    if (e.kind === 'step_started') started.add(index)
    if (e.kind === 'step_completed') done.set(index, e.detail ?? {})
  }
  const running = mission.status === 'running'
  return mission.plan.map((_, i) => {
    const d = done.get(i + 1)
    if (d) {
      return {
        state: 'done',
        mode: d.mode === 'synthesis' ? 'synthesis' : 'documents',
        refs: Array.isArray(d.refs) ? d.refs.filter((n): n is number => typeof n === 'number') : [],
        newRefs: typeof d.new_refs === 'number' ? d.new_refs : null,
        notes: typeof d.notes === 'string' ? d.notes : '',
      }
    }
    return { state: running && started.has(i + 1) ? 'current' : 'todo', refs: [], newRefs: null, notes: '' }
  })
}

const EVENT_LABELS: Record<string, string> = {
  planned: 'Plan proposé',
  approved: 'Plan approuvé',
  started: 'Exécution démarrée',
  step_started: 'Étape démarrée',
  step_completed: 'Étape terminée',
  sources_retrieved: 'Documents récupérés',
  retry_scheduled: 'Nouvelle tentative programmée',
  lease_expired: 'Exécution interrompue, reprise',
  cancel_requested: 'Annulation demandée',
  cancelled: 'Mission annulée',
  failed: 'Mission en échec',
  completed: 'Résultat produit',
}

export type TimelineEntry = { label: string; at: string; detail?: string }

/** The mission's history as recorded: its creation time, then each event the
 * backend wrote, in order, with what it carries (counts, attempt). */
export function missionTimeline(mission: Pick<AgentMission, 'created_at' | 'events'>): TimelineEntry[] {
  const entries: TimelineEntry[] = [{ label: 'Mission créée', at: mission.created_at }]
  for (const e of mission.events ?? []) {
    const d = e.detail ?? {}
    let detail: string | undefined
    if (e.kind === 'sources_retrieved' && typeof d.count === 'number') detail = `${d.count} document${d.count > 1 ? 's' : ''}`
    if (e.kind === 'started' && typeof d.attempt === 'number' && d.attempt > 1) detail = `tentative ${d.attempt}`
    if ((e.kind === 'step_started' || e.kind === 'step_completed') && typeof d.index === 'number') {
      detail = `n° ${d.index}${typeof d.title === 'string' ? ` · ${d.title}` : ''}`
      if (e.kind === 'step_completed' && Array.isArray(d.refs)) {
        detail += d.refs.length ? ` · ${d.refs.length} extrait${d.refs.length > 1 ? 's' : ''}` : ' · intégrée à la synthèse'
      }
    }
    if (e.kind === 'completed' && Array.isArray(d.verified_refs)) {
      const n = d.verified_refs.length
      detail = `${n} source${n > 1 ? 's' : ''} vérifiée${n > 1 ? 's' : ''}`
    }
    if (e.kind === 'failed' && typeof d.reason === 'string') detail = MISSION_ERRORS[d.reason]
    entries.push({ label: EVENT_LABELS[e.kind] ?? e.kind, at: e.created_at, detail })
  }
  return entries
}

/** Real execution time: from the last start to the end event that follows
 * it. null when either is missing - never an estimate. */
export function executionDuration(mission: Pick<AgentMission, 'events'>): number | null {
  const events = mission.events ?? []
  const start = events.map((e) => e.kind).lastIndexOf('started')
  if (start < 0) return null
  const end = events.slice(start + 1).find((e) => e.kind === 'completed' || e.kind === 'failed' || e.kind === 'cancelled')
  if (!end) return null
  const ms = Date.parse(end.created_at) - Date.parse(events[start].created_at)
  return Number.isFinite(ms) && ms >= 0 ? ms : null
}

/** From the approval to the end (waiting in the queue included), from the
 * stored timestamps; null when one is missing. */
export function durationSinceApproval(mission: Pick<AgentMission, 'approved_at' | 'finished_at'>): number | null {
  if (!mission.approved_at || !mission.finished_at) return null
  const ms = Date.parse(mission.finished_at) - Date.parse(mission.approved_at)
  return Number.isFinite(ms) && ms >= 0 ? ms : null
}

export function formatDuration(ms: number): string {
  const seconds = Math.round(ms / 1000)
  if (seconds < 60) return `${seconds} s`
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return `${minutes} min ${String(seconds % 60).padStart(2, '0')} s`
  return `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, '0')} min`
}

export type MissionSource = AgentMission['sources'][number] & { ref: number }

/** The sources of a mission, never mixed up: verified (cited, and the citing
 * passage backed by the document's text), cited but not verified, merely
 * consulted (retrieved, not cited), and the references the report makes to
 * numbers that were never handed out. A mission completed before this check
 * existed has no status on its sources: all of them are "consulted". */
export function groupSources(mission: Pick<AgentMission, 'sources' | 'events'>): {
  verified: MissionSource[]
  unverified: MissionSource[]
  consulted: MissionSource[]
  unknownRefs: number[]
  checked: boolean
} {
  const withRef: MissionSource[] = mission.sources.map((s, i) => ({ ...s, ref: s.ref ?? i + 1 }))
  const completed = (mission.events ?? []).find((e) => e.kind === 'completed')
  const unknown = completed?.detail?.unknown_refs
  return {
    verified: withRef.filter((s) => s.status === 'verified'),
    unverified: withRef.filter((s) => s.status === 'cited_unverified'),
    consulted: withRef.filter((s) => s.status !== 'verified' && s.status !== 'cited_unverified'),
    unknownRefs: Array.isArray(unknown) ? unknown.filter((n): n is number => typeof n === 'number') : [],
    checked: mission.sources.some((s) => s.status != null),
  }
}

/** The report as written by the model, minus the wording meant for the
 * machine, not the reader ("Fin du rapport", "les extraits numérotés
 * fournis"). Facts, figures and citations are left untouched. */
export function presentReport(markdown: string): string {
  return markdown
    .split('\n')
    .filter((line) => !/^[\s#>*_-]*fin du rapport[\s.*_:!]*$/i.test(line))
    .join('\n')
    .replace(/extraits numérotés fournis/gi, 'documents sources cités')
    .replace(/\n{3,}/g, '\n\n')
    .trim()
}

/** One line of a mission request, for the list. */
export function requestExcerpt(request: string, max = 110): string {
  const line = request.replace(/\s+/g, ' ').trim()
  return line.length > max ? `${line.slice(0, max - 1).trimEnd()}…` : line
}

/** The backend stores at most 255 characters (AgentStatusIn.reason). */
export const SUSPENSION_REASON_MAX = 255

/** Why a suspension reason cannot be sent yet, or null when it can. The
 * employee sees this reason on their agent, so it is required here even
 * though the API accepts none. */
export function suspensionReasonError(raw: string): string | null {
  const reason = raw.trim()
  if (reason.length < 3) return 'Indiquez un motif (3 caractères au minimum).'
  if (reason.length > SUSPENSION_REASON_MAX) return `Le motif ne doit pas dépasser ${SUSPENSION_REASON_MAX} caractères.`
  if ([...reason].some((ch) => ch.charCodeAt(0) < 32 || ch.charCodeAt(0) === 127)) return 'Le motif contient des caractères non autorisés.'
  return null
}
