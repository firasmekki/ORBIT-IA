import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { ApiError } from '../api/client'
import {
  adminAgentAudit,
  adminAgentCatalogue,
  adminAgentStats,
  adminListAgents,
  adminSetAgentStatus,
  adminSetSkillPolicy,
  type AdminAgent,
  type AgentAuditEvent,
  type AgentSkill,
  type AgentStats,
  type SkillPolicy,
} from '../api/agents'
import { SUSPENSION_REASON_MAX, suspensionReasonError } from '../lib/agent'
import { RoleBadge } from './Badges'
import { IconClose } from './Icons'
import { useToast } from './toastContext'

const ROLES = ['DIRECTOR', 'HR', 'ACCOUNTANT', 'DEVELOPER', 'EMPLOYEE']
const STATUS_LABELS: Record<string, string> = { active: 'Actif', suspended: 'Suspendu', not_created: 'Pas encore utilisé' }
const ACTION_LABELS: Record<string, string> = {
  AGENT_SKILL_POLICY_SET: 'Restriction de compétence',
  AGENT_STATUS_CHANGED: "Statut d'un agent",
  AGENT_PROFILE_CREATED: 'Agent créé',
}
const SECTIONS = [
  { id: 'overview', label: "Vue d'ensemble" },
  { id: 'agents', label: 'Agents' },
  { id: 'skills', label: 'Compétences' },
  { id: 'audit', label: 'Audit' },
] as const
type Section = (typeof SECTIONS)[number]['id']
type StatusFilter = 'all' | AdminAgent['agent_status']

/** Paramètres › Agents (Director only). Restrictions can only REMOVE a skill;
 * no route here returns an employee's agent context, memories, missions or
 * conversations - only states, counts and governance events. */
export function AgentAdminPanel() {
  const [section, setSection] = useState<Section>('overview')
  const [skills, setSkills] = useState<AgentSkill[]>([])
  const [policies, setPolicies] = useState<SkillPolicy[]>([])
  const [agents, setAgents] = useState<AdminAgent[] | null>(null)
  const [stats, setStats] = useState<AgentStats | null>(null)
  const [audit, setAudit] = useState<AgentAuditEvent[]>([])
  const [error, setError] = useState<string | null>(null)
  const [scope, setScope] = useState<'global' | 'role' | 'user'>('global')
  const [principal, setPrincipal] = useState('')
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all')
  const [suspending, setSuspending] = useState<AdminAgent | null>(null)
  const toast = useToast()

  const load = useCallback(() => {
    Promise.all([adminAgentCatalogue(), adminListAgents(), adminAgentStats(), adminAgentAudit()])
      .then(([catalogue, list, counts, events]) => {
        setError(null)
        setSkills(catalogue.skills)
        setPolicies(catalogue.policies)
        setAgents(list)
        setStats(counts)
        setAudit(events)
      })
      .catch((err) => setError(err instanceof ApiError ? err.message : 'Impossible de charger le centre de contrôle.'))
  }, [])
  useEffect(load, [load])

  const target = scope === 'global' ? '*' : principal
  function disabledAt(skillId: string): boolean {
    return policies.some((p) => p.skill_id === skillId && p.scope === scope && p.principal === target && !p.enabled)
  }

  async function toggle(skillId: string) {
    if (scope !== 'global' && !principal) return
    setError(null)
    const restricting = !disabledAt(skillId)
    try {
      await adminSetSkillPolicy({ scope, principal: scope === 'global' ? undefined : principal, skill_id: skillId, enabled: !restricting })
      toast(restricting ? 'Compétence restreinte.' : 'Restriction levée.', 'success')
      load()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Restriction refusée.')
    }
  }

  async function reactivate(agent: AdminAgent) {
    setError(null)
    try {
      await adminSetAgentStatus(agent.user_id, 'active')
      toast(`Agent de ${agent.full_name} réactivé.`, 'success')
      load()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Changement refusé.')
    }
  }

  if (agents === null && !error) return <div className="centered-spinner"><div className="spinner" /></div>

  const allAgents = agents ?? []
  const shownAgents = allAgents.filter((a) => statusFilter === 'all' || a.agent_status === statusFilter)
  const restrictions = policies.filter((p) => !p.enabled)

  return (
    <div className="agent-admin">
      {error && (
        <div className="error-banner" role="alert">
          {error}{' '}
          <button type="button" className="btn btn-sm" onClick={load}>Réessayer</button>
        </div>
      )}
      <p className="agent-note">
        Vous pouvez restreindre des compétences et suspendre un agent. Vous ne pouvez ni consulter ni modifier le contexte,
        les mémoires, les missions ou les conversations d'un collaborateur, et aucune règle ne peut accorder davantage que
        ses droits.
      </p>

      <div className="segmented agent-admin-tabs" role="tablist" aria-label="Sections du centre de contrôle">
        {SECTIONS.map((s) => (
          <button key={s.id} type="button" role="tab" aria-selected={section === s.id} onClick={() => setSection(s.id)}>
            {s.label}
          </button>
        ))}
      </div>

      {section === 'overview' && stats && (
        <>
          <div className="agent-tiles">
            <Tile label="Agents actifs" value={stats.profiles.active ?? 0} />
            <Tile label="Agents suspendus" value={stats.profiles.suspended ?? 0} />
            <Tile label="Plans à valider" value={stats.missions.draft ?? 0} />
            <Tile label="Missions terminées" value={stats.missions.completed ?? 0} />
            <Tile label="Missions en échec" value={stats.missions.failed ?? 0} />
            <Tile label="Mémoires actives" value={stats.memories.active ?? 0} />
            <Tile label="Processus validés" value={stats.playbooks.validated ?? 0} />
            <Tile label="Restrictions actives" value={restrictions.length} />
          </div>
          <p className="agent-note">Comptages pour toute l'organisation : aucun nom, aucun contenu.</p>
        </>
      )}

      {section === 'agents' && (
        <section className="card" aria-label="Agents des collaborateurs">
          <div className="card-toolbar">
            <div className="segmented" role="group" aria-label="Filtrer par statut">
              {(['all', 'active', 'suspended', 'not_created'] as const).map((value) => (
                <button key={value} type="button" aria-pressed={statusFilter === value} onClick={() => setStatusFilter(value)}>
                  {value === 'all' ? 'Tous' : STATUS_LABELS[value]}
                </button>
              ))}
            </div>
            <span className="muted-sm">{shownAgents.length} / {allAgents.length}</span>
          </div>
          {shownAgents.length === 0 ? (
            <div className="empty-state">Aucun agent dans ce filtre.</div>
          ) : (
            <div className="table-wrap">
              <table className="data-table">
                <thead><tr><th>Collaborateur</th><th>Rôle</th><th>Agent</th><th aria-label="Actions" /></tr></thead>
                <tbody>
                  {shownAgents.map((a) => (
                    <tr key={a.user_id}>
                      <td>{a.full_name}</td>
                      <td><RoleBadge role={a.role} /></td>
                      <td>
                        <span className={`badge ${a.agent_status === 'suspended' ? 'badge-deny' : a.agent_status === 'active' ? 'badge-allow' : 'badge-system'}`}>
                          {STATUS_LABELS[a.agent_status] ?? a.agent_status}
                        </span>
                        {a.status_reason && <div className="agent-note">{a.status_reason}</div>}
                      </td>
                      <td>
                        {a.agent_status === 'suspended' ? (
                          <button type="button" className="btn btn-sm" onClick={() => reactivate(a)}>Réactiver</button>
                        ) : (
                          <button type="button" className="btn btn-sm btn-danger" onClick={() => setSuspending(a)}>Suspendre</button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {section === 'skills' && (
        <section className="card" aria-label="Catalogue et restrictions">
          <div className="card-toolbar">
            <select className="input doc-filter" value={scope} aria-label="Portée" onChange={(e) => { setScope(e.target.value as typeof scope); setPrincipal('') }}>
              <option value="global">Toute l'organisation</option>
              <option value="role">Un rôle</option>
              <option value="user">Un collaborateur</option>
            </select>
            {scope === 'role' && (
              <select className="input doc-filter" value={principal} aria-label="Rôle" onChange={(e) => setPrincipal(e.target.value)}>
                <option value="">Choisir un rôle…</option>
                {ROLES.map((r) => <option key={r} value={r}>{r}</option>)}
              </select>
            )}
            {scope === 'user' && (
              <select className="input doc-filter" value={principal} aria-label="Collaborateur" onChange={(e) => setPrincipal(e.target.value)}>
                <option value="">Choisir un collaborateur…</option>
                {allAgents.map((a) => <option key={a.user_id} value={a.user_id}>{a.full_name}</option>)}
              </select>
            )}
            <span className="muted-sm">Une restriction retire une compétence ; elle n'en accorde jamais.</span>
          </div>
          <div className="table-wrap">
            <table className="data-table">
              <thead><tr><th>Compétence</th><th>Version</th><th>Sensibilité</th><th>Pour cette portée</th><th>Restrictions</th><th aria-label="Actions" /></tr></thead>
              <tbody>
                {skills.map((s) => {
                  const off = disabledAt(s.id)
                  return (
                    <tr key={s.id}>
                      <td><strong>{s.name}</strong><div className="agent-note">{s.description}</div></td>
                      <td>v{s.version}</td>
                      <td>{s.sensitivity}</td>
                      <td><span className={`badge ${off ? 'badge-deny' : 'badge-allow'}`}>{off ? 'Restreinte' : 'Selon les droits'}</span></td>
                      <td>{restrictions.filter((p) => p.skill_id === s.id).length}</td>
                      <td>
                        <button type="button" className={`btn btn-sm${off ? '' : ' btn-danger'}`} disabled={scope !== 'global' && !principal} onClick={() => toggle(s.id)}>
                          {off ? 'Lever la restriction' : 'Restreindre'}
                        </button>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {section === 'audit' && (
        <section className="card card-pad" aria-label="Événements de gouvernance">
          <p className="agent-note">
            Restrictions, suspensions, créations d'agents et refus. Le journal complet reste dans Journal d'audit.
          </p>
          {audit.length === 0 ? (
            <div className="empty-state">Aucun événement de gouvernance pour le moment.</div>
          ) : (
            <ul className="agent-admin-audit">
              {audit.map((e, i) => (
                <li key={`${e.created_at}-${i}`}>
                  <span className="audit-when">{new Date(e.created_at).toLocaleString('fr-FR')}</span>
                  <strong>{ACTION_LABELS[e.action] ?? e.action}</strong>
                  <span className={`badge ${e.decision === 'DENY' ? 'badge-deny' : 'badge-allow'}`}>{e.decision === 'DENY' ? 'Refusé' : 'Autorisé'}</span>
                  <span>{e.username ?? '—'}</span>
                  <span className="agent-note">{describe(e)}</span>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {suspending && (
        <SuspendAgentDialog
          agent={suspending}
          onClose={() => setSuspending(null)}
          onSuspended={() => {
            toast(`Agent de ${suspending.full_name} suspendu.`, 'success')
            setSuspending(null)
            load()
          }}
        />
      )}
    </div>
  )
}

/** Asks the reason of a suspension, which the employee will see on their
 * agent. Same authorization as before: the backend decides (Director only). */
function SuspendAgentDialog({ agent, onClose, onSuspended }: { agent: AdminAgent; onClose: () => void; onSuspended: () => void }) {
  const [reason, setReason] = useState('')
  const [touched, setTouched] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const fieldRef = useRef<HTMLTextAreaElement>(null)
  const invalid = suspensionReasonError(reason)

  useEffect(() => {
    fieldRef.current?.focus()
  }, [])
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !busy) onClose()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [busy, onClose])

  async function submit(event: FormEvent) {
    event.preventDefault()
    setTouched(true)
    if (invalid || busy) return
    setBusy(true)
    setError(null)
    try {
      await adminSetAgentStatus(agent.user_id, 'suspended', reason.trim())
      onSuspended()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'La suspension a échoué. Réessayez.')
      setBusy(false)
    }
  }

  return (
    <div className="modal-overlay" onClick={busy ? undefined : onClose}>
      <form className="modal-card" style={{ maxWidth: 480 }} role="dialog" aria-modal="true" aria-labelledby="suspend-agent-title"
        onClick={(e) => e.stopPropagation()} onSubmit={submit} noValidate>
        <div className="modal-header">
          <h3 id="suspend-agent-title">Suspendre l'agent de {agent.full_name} ?</h3>
          {!busy && (
            <button type="button" className="modal-close" aria-label="Fermer" onClick={onClose}>
              <IconClose size={16} />
            </button>
          )}
        </div>
        <div className="modal-body" style={{ whiteSpace: 'normal' }}>
          {error && <div className="error-banner" role="alert">{error}</div>}
          <p className="agent-note" style={{ marginBottom: 12 }}>
            L'agent ne répondra plus et n'exécutera plus aucune mission ; ses missions en file échoueront. Les mémoires
            du collaborateur restent les siennes. Le motif lui sera affiché.
          </p>
          <label className="field-label" htmlFor="suspend-reason">Motif de la suspension</label>
          <textarea id="suspend-reason" ref={fieldRef} className="input" rows={3} maxLength={SUSPENSION_REASON_MAX} value={reason}
            disabled={busy} aria-invalid={touched && Boolean(invalid)} aria-describedby="suspend-reason-help"
            onChange={(e) => setReason(e.target.value)} onBlur={() => setTouched(true)} />
          <div id="suspend-reason-help" className={touched && invalid ? 'field-error' : 'muted-sm'} style={{ marginTop: 4 }}>
            {touched && invalid ? invalid : `${reason.trim().length} / ${SUSPENSION_REASON_MAX} caractères`}
          </div>
          <div style={{ display: 'flex', gap: 10, justifyContent: 'flex-end', marginTop: 20 }}>
            <button type="button" className="btn" onClick={onClose} disabled={busy}>Annuler</button>
            <button type="submit" className="btn btn-danger-solid" disabled={busy || (touched && Boolean(invalid))}>
              {busy ? 'Suspension…' : "Suspendre l'agent"}
            </button>
          </div>
        </div>
      </form>
    </div>
  )
}

/** A readable line from the whitelisted detail fields (scope, skill, status). */
function describe(event: AgentAuditEvent): string {
  const d = event.detail
  const who = event.target ?? 'un collaborateur'
  if (event.action === 'AGENT_SKILL_POLICY_SET') {
    const scope = d.scope === 'global' ? "toute l'organisation" : d.scope === 'role' ? `le rôle ${who}` : who
    return `${String(d.skill_id ?? '')} : ${d.enabled ? 'restriction levée' : 'restreinte'} pour ${scope}`
  }
  if (event.action === 'AGENT_STATUS_CHANGED') return `Agent de ${who} ${d.status === 'suspended' ? 'suspendu' : 'réactivé'}`
  if (event.action === 'AGENT_PROFILE_CREATED') return `Agent de ${who}`
  return event.reason ?? ''
}

function Tile({ label, value }: { label: string; value: number }) {
  return (
    <div className="card agent-tile">
      <span className="agent-tile-value">{value}</span>
      <span>{label}</span>
    </div>
  )
}
