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

const PROGRESS_LABELS = ['Plan proposé', 'Plan approuvé', 'Exécution', 'Sources consultées', 'Résultat']

/** The mission's real progress, from its status and recorded events only:
 * plan proposed -> approved -> running -> sources read -> result. A failed
 * or cancelled mission marks the step where it stopped. */
export function missionProgress(mission: Pick<AgentMission, 'status' | 'events' | 'approved_at'>): { label: string; state: ProgressState }[] {
  const kinds = new Set((mission.events ?? []).map((e) => e.kind))
  const s = mission.status
  const reached = [
    true,
    Boolean(mission.approved_at) || kinds.has('approved'),
    kinds.has('started') || s === 'running' || s === 'completed',
    kinds.has('sources_retrieved') || s === 'completed',
    s === 'completed',
  ]
  const ended = s === 'failed' || s === 'cancelled'
  const firstMissing = reached.indexOf(false)
  return PROGRESS_LABELS.map((label, i) => ({
    label,
    state: reached[i] ? 'done' : i === firstMissing ? (ended ? 'error' : 'current') : 'todo',
  }))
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
