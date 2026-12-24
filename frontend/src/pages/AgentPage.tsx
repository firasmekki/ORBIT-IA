import { useCallback, useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { ApiError } from '../api/client'
import {
  approveMemory,
  approveMission,
  archivePlaybook,
  cancelMission,
  createMemory,
  deleteMemory,
  deletePlaybook,
  editMemory,
  getActivity,
  getAgentConversation,
  getMission,
  getMyAgent,
  getMySkills,
  listAgentConversations,
  listMemories,
  listMissions,
  listPlaybooks,
  memoryVersions,
  planMission,
  rejectMemory,
  saveMissionAsPlaybook,
  sendAgentMessage,
  updateMyAgent,
  validatePlaybook,
  type AgentActivity,
  type AgentMemory,
  type AgentMission,
  type AgentPlaybook,
  type AgentPreferences,
  type AgentProfile,
  type AgentSkills,
  type MemoryCategory,
  type MemoryVersion,
} from '../api/agents'
import { MarkdownMessage } from '../components/MarkdownMessage'
import {
  IconActivity,
  IconAgent,
  IconChat,
  IconMemory,
  IconMissions,
  IconProcess,
  IconSend,
} from '../components/Icons'
import { useToast } from '../components/toastContext'
import {
  MEMORY_CATEGORY_LABELS,
  MISSION_ERRORS,
  MISSION_GROUPS,
  MISSION_STATUS,
  SENSITIVITY_LABELS,
  UNAVAILABLE_REASONS,
  canApprove,
  canCancel,
  durationSinceApproval,
  executionDuration,
  formatDuration,
  groupSources,
  initials,
  isActiveMission,
  missionGroup,
  missionProgress,
  missionTimeline,
  planStepStates,
  newIdempotencyKey,
  presentReport,
  requestExcerpt,
  type MissionGroup,
  type MissionSource,
} from '../lib/agent'
import type { ConversationSummary, MessageOut } from '../types'

const TABS = [
  { hash: '', label: "Vue d'ensemble", icon: IconAgent },
  { hash: '#conversation', label: 'Conversation', icon: IconChat },
  { hash: '#missions', label: 'Missions', icon: IconMissions },
  { hash: '#memoire', label: 'Mémoire', icon: IconMemory },
  { hash: '#processus', label: 'Processus', icon: IconProcess },
  { hash: '#activite', label: 'Activité', icon: IconActivity },
] as const

function errorText(err: unknown, fallback: string): string {
  return err instanceof ApiError || err instanceof Error ? err.message : fallback
}

function formatDate(iso: string | null): string {
  return iso ? new Date(iso).toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' }) : ''
}

/** "Mon Agent": the employee's own digital colleague - its context, skills,
 * conversation, missions, memory, workflows and activity. Everything comes
 * from the backend; nothing here is sample data. */
export function AgentPage() {
  const location = useLocation()
  const navigate = useNavigate()
  const tab = TABS.some((t) => t.hash === location.hash) ? location.hash : ''
  const [profile, setProfile] = useState<AgentProfile | null>(null)
  const [skills, setSkills] = useState<AgentSkills | null>(null)
  const [activity, setActivity] = useState<AgentActivity | null>(null)
  const [error, setError] = useState<string | null>(null)

  const refreshActivity = useCallback(() => {
    getActivity().then(setActivity, () => {})
  }, [])

  const load = useCallback(() => {
    Promise.all([getMyAgent(), getMySkills()])
      .then(([p, s]) => {
        setError(null)
        setProfile(p)
        setSkills(s)
      })
      .catch((err) => setError(errorText(err, 'Impossible de charger votre agent.')))
    refreshActivity()
  }, [refreshActivity])

  useEffect(load, [load])

  const suspended = profile?.status === 'suspended'
  const badge = (hash: string) => {
    if (!activity) return 0
    if (hash === '#memoire') return activity.pending_memories
    if (hash === '#processus') return activity.pending_playbooks
    if (hash === '#missions') return activity.draft_missions
    return 0
  }

  if (error && !profile) {
    return (
      <div className="page">
        <div className="error-banner" role="alert">
          {error}{' '}
          <button type="button" className="btn" onClick={load}>
            Réessayer
          </button>
        </div>
      </div>
    )
  }
  if (!profile || !skills) {
    return (
      <div className="centered-spinner" aria-busy="true">
        <div className="spinner" />
      </div>
    )
  }

  return (
    <div className="page agent-page">
      <AgentHeader profile={profile} skillCount={skills.skills.length} />
      {suspended && (
        <div className="error-banner" role="alert">
          Votre agent est suspendu par l'administration{profile.status_reason ? ` (${profile.status_reason})` : ''} : il ne
          répond plus et n'exécute aucune mission. Vos mémoires restent consultables et supprimables.
        </div>
      )}

      <div className="agent-tabs" role="tablist" aria-label="Sections de votre agent">
        {TABS.map((t) => (
          <button
            key={t.hash || 'overview'}
            type="button"
            role="tab"
            aria-selected={tab === t.hash}
            className={`agent-tab${tab === t.hash ? ' is-active' : ''}`}
            onClick={() => navigate({ hash: t.hash })}
          >
            <t.icon size={15} />
            {t.label}
            {badge(t.hash) > 0 && <span className="agent-tab-count">{badge(t.hash)}</span>}
          </button>
        ))}
      </div>

      <div role="tabpanel">
        {tab === '' && (
          <>
            <ContextForm profile={profile} disabled={suspended} onSaved={setProfile} />
            <SkillsCenter skills={skills} />
          </>
        )}
        {tab === '#conversation' && <AgentConversation profile={profile} disabled={suspended} onTurn={refreshActivity} />}
        {tab === '#missions' && <MissionsPanel disabled={suspended} onChange={refreshActivity} />}
        {tab === '#memoire' && <MemoryPanel disabled={suspended} onChange={refreshActivity} />}
        {tab === '#processus' && (
          <PlaybooksPanel disabled={suspended} onChange={refreshActivity} onUsed={() => navigate({ hash: '#missions' })} />
        )}
        {tab === '#activite' && <ActivityPanel activity={activity} onRefresh={refreshActivity} />}
      </div>
    </div>
  )
}

// --- header --------------------------------------------------------------------------------------

function AgentHeader({ profile, skillCount }: { profile: AgentProfile; skillCount: number }) {
  const active = profile.status === 'active'
  return (
    <section className="card agent-header" aria-label="Votre agent">
      <div className="agent-avatar" aria-hidden="true">
        {initials(profile.display_name)}
        <span className={`agent-presence${active ? ' is-active' : ''}`} />
      </div>
      <div className="agent-header-main">
        <div className="agent-header-title">
          <h1>{profile.display_name}</h1>
          <span className={`badge ${active ? 'badge-allow' : 'badge-deny'}`}>{active ? 'Actif' : 'Suspendu'}</span>
        </div>
        <p className="agent-welcome">
          {active
            ? `Bonjour ${profile.owner_name.split(' ')[0]}, je travaille avec vos documents et vos droits actuels. Je propose, vous validez.`
            : 'Cet agent est suspendu.'}
        </p>
        <div className="agent-meta">
          <span>Agent de {profile.owner_name}</span>
          <span>Modèle local : {profile.model}</span>
          <span>
            {skillCount} compétence{skillCount > 1 ? 's' : ''} disponible{skillCount > 1 ? 's' : ''}
          </span>
        </div>
      </div>
    </section>
  )
}

// --- B2: personal context ------------------------------------------------------------------------

function ContextForm({ profile, disabled, onSaved }: { profile: AgentProfile; disabled: boolean; onSaved: (p: AgentProfile) => void }) {
  const [displayName, setDisplayName] = useState(profile.display_name)
  const [jobTitle, setJobTitle] = useState(profile.job_title)
  const [workContext, setWorkContext] = useState(profile.work_context)
  const [prefs, setPrefs] = useState<AgentPreferences>(profile.preferences)
  const [saving, setSaving] = useState(false)
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null)

  async function save(e: FormEvent) {
    e.preventDefault()
    setSaving(true)
    setMessage(null)
    try {
      const saved = await updateMyAgent({ display_name: displayName.trim(), job_title: jobTitle, work_context: workContext, preferences: prefs })
      onSaved(saved)
      setMessage({ ok: true, text: 'Contexte enregistré.' })
    } catch (err) {
      setMessage({ ok: false, text: errorText(err, "Impossible d'enregistrer le contexte.") })
    } finally {
      setSaving(false)
    }
  }

  return (
    <form className="card card-pad agent-section" onSubmit={save} aria-labelledby="agent-context-title">
      <div className="agent-section-head">
        <h2 id="agent-context-title">Contexte personnel</h2>
        <p>Ce que votre agent sait de votre travail. Ce sont des informations, jamais des droits : vos accès restent ceux de votre rôle.</p>
      </div>
      <div className="agent-form-grid">
        <div className="field">
          <label className="field-label" htmlFor="agent-name">Nom de l'agent</label>
          <input id="agent-name" className="input" maxLength={80} required value={displayName} disabled={disabled} onChange={(e) => setDisplayName(e.target.value)} />
        </div>
        <div className="field">
          <label className="field-label" htmlFor="agent-job">Fonction</label>
          <input id="agent-job" className="input" maxLength={120} placeholder="Ex. Ingénieur études électriques" value={jobTitle} disabled={disabled} onChange={(e) => setJobTitle(e.target.value)} />
        </div>
        <div className="field">
          <span className="field-label">Département(s)</span>
          <div className="agent-readonly" title="Défini par votre rôle ; modifiable uniquement par le Directeur.">
            {profile.departments.length ? profile.departments.join(', ') : '—'}
          </div>
        </div>
        <div className="field">
          <label className="field-label" htmlFor="agent-language">Langue des réponses</label>
          <select id="agent-language" className="input" value={prefs.language ?? ''} disabled={disabled}
            onChange={(e) => setPrefs({ ...prefs, language: (e.target.value || undefined) as AgentPreferences['language'] })}>
            <option value="">Automatique</option>
            <option value="fr">Français</option>
            <option value="en">Anglais</option>
          </select>
        </div>
        <div className="field">
          <label className="field-label" htmlFor="agent-tone">Style de communication</label>
          <select id="agent-tone" className="input" value={prefs.tone ?? ''} disabled={disabled}
            onChange={(e) => setPrefs({ ...prefs, tone: (e.target.value || undefined) as AgentPreferences['tone'] })}>
            <option value="">Par défaut</option>
            <option value="neutral">Neutre</option>
            <option value="formal">Formel</option>
            <option value="friendly">Chaleureux</option>
          </select>
        </div>
        <div className="field">
          <label className="field-label" htmlFor="agent-length">Niveau de détail</label>
          <select id="agent-length" className="input" value={prefs.answer_length ?? ''} disabled={disabled}
            onChange={(e) => setPrefs({ ...prefs, answer_length: (e.target.value || undefined) as AgentPreferences['answer_length'] })}>
            <option value="">Par défaut</option>
            <option value="short">Synthétique</option>
            <option value="standard">Standard</option>
            <option value="detailed">Détaillé</option>
          </select>
        </div>
      </div>
      <div className="field">
        <label className="field-label" htmlFor="agent-context">Responsabilités</label>
        <textarea id="agent-context" className="input" rows={4} maxLength={4000} value={workContext} disabled={disabled}
          placeholder="Vos missions, vos projets en cours, ce que l'agent doit savoir pour vous aider."
          onChange={(e) => setWorkContext(e.target.value)} />
      </div>
      {message && <div className={message.ok ? 'success-banner' : 'error-banner'} role="status">{message.text}</div>}
      <button type="submit" className="btn btn-primary" disabled={disabled || saving || !displayName.trim()}>
        {saving ? 'Enregistrement…' : 'Enregistrer'}
      </button>
    </form>
  )
}

// --- skills center ---------------------------------------------------------------------------------

function SkillsCenter({ skills }: { skills: AgentSkills }) {
  return (
    <section className="agent-section" aria-labelledby="agent-skills-title">
      <div className="agent-section-head">
        <h2 id="agent-skills-title">Compétences</h2>
        <p>Calculées à chaque utilisation à partir de vos droits actuels et des règles de l'administration.</p>
      </div>
      <div className="skill-grid">
        {skills.skills.map((s) => (
          <SkillCard key={s.id} name={s.name} description={s.description} version={s.version} sensitivity={s.sensitivity}
            requires={s.requires.tools} available />
        ))}
        {skills.unavailable.map((s) => (
          <SkillCard key={s.id} name={s.name} description={s.description} version={s.version} sensitivity={s.sensitivity}
            requires={s.requires.tools} available={false} reason={UNAVAILABLE_REASONS[s.reason] ?? 'Indisponible'} />
        ))}
      </div>
    </section>
  )
}

function SkillCard(props: { name: string; description: string; version: string; sensitivity: string; requires: string[]; available: boolean; reason?: string }) {
  return (
    <div className={`card skill-card${props.available ? '' : ' is-unavailable'}`}>
      <div className="skill-card-head">
        <strong>{props.name}</strong>
        <span className={`badge ${props.available ? 'badge-allow' : 'badge-system'}`}>{props.available ? 'Disponible' : 'Indisponible'}</span>
      </div>
      <p>{props.description}</p>
      <div className="skill-card-meta">
        <span>v{props.version}</span>
        <span>{SENSITIVITY_LABELS[props.sensitivity] ?? props.sensitivity}</span>
        {props.requires.length > 0 && <span title={props.requires.join(', ')}>{props.requires.length} outil(s) requis</span>}
      </div>
      {!props.available && props.reason && <div className="skill-card-reason">{props.reason}</div>}
    </div>
  )
}

// --- B6: conversation through the existing chat engine ----------------------------------------------

function AgentConversation({ profile, disabled, onTurn }: { profile: AgentProfile; disabled: boolean; onTurn: () => void }) {
  const [messages, setMessages] = useState<MessageOut[]>([])
  const [conversationId, setConversationId] = useState<string | undefined>()
  // Conversations started here, most recent first (owner-only on the server).
  const [conversations, setConversations] = useState<ConversationSummary[] | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [input, setInput] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const scrollRef = useRef<HTMLDivElement>(null)
  // The conversation last asked for: a slower, older answer never overwrites it.
  const wantedRef = useRef<string | undefined>(undefined)

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight })
  }, [messages, sending])

  const openConversation = useCallback((id: string | undefined) => {
    wantedRef.current = id
    setError(null)
    setLoadError(null)
    if (!id) {
      setConversationId(undefined)
      setMessages([])
      setLoading(false)
      return
    }
    setLoading(true)
    getAgentConversation(id)
      .then((detail) => {
        if (wantedRef.current !== id) return
        setConversationId(detail.id)
        setMessages(detail.messages)
      })
      .catch((err) => {
        if (wantedRef.current === id) setLoadError(errorText(err, 'Impossible de charger cette conversation.'))
      })
      .finally(() => {
        if (wantedRef.current === id) setLoading(false)
      })
  }, [])

  const loadConversations = useCallback(() => {
    listAgentConversations()
      .then((list) => {
        setConversations(list)
        openConversation(list[0]?.id) // resume the most recent one
      })
      .catch((err) => {
        setConversations([])
        setLoadError(errorText(err, 'Impossible de charger vos conversations.'))
        setLoading(false)
      })
  }, [openConversation])

  useEffect(loadConversations, [loadConversations])

  async function send() {
    const text = input.trim()
    if (!text || sending || disabled || loading) return
    setError(null)
    setSending(true)
    setInput('')
    setMessages((prev) => [...prev, { id: `local-${Date.now()}`, role: 'user', content: text, sources: [], tool_trace: [], created_at: new Date().toISOString() }])
    try {
      const response = await sendAgentMessage(text, conversationId)
      if (!conversationId) {
        wantedRef.current = response.conversation_id
        setConversations((prev) => [
          { id: response.conversation_id, title: text.slice(0, 60), created_at: new Date().toISOString(), workspace_id: null, agent: true },
          ...(prev ?? []),
        ])
      }
      setConversationId(response.conversation_id)
      if (response.message) setMessages((prev) => [...prev, response.message as MessageOut])
      onTurn()
    } catch (err) {
      setError(errorText(err, "L'agent n'a pas pu répondre."))
    } finally {
      setSending(false)
    }
  }

  function onKey(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      void send()
    }
  }

  return (
    <section className="card agent-chat" aria-label="Conversation avec votre agent">
      <div className="agent-chat-toolbar">
        <select className="input" aria-label="Conversation" value={conversationId ?? ''} disabled={sending || conversations === null}
          onChange={(e) => openConversation(e.target.value || undefined)}>
          <option value="">Nouvelle conversation</option>
          {(conversations ?? []).map((c) => (
            <option key={c.id} value={c.id}>{c.title} — {formatDate(c.created_at)}</option>
          ))}
        </select>
        <button type="button" className="btn btn-sm" disabled={sending || (!conversationId && messages.length === 0)}
          onClick={() => openConversation(undefined)}>
          Nouvelle conversation
        </button>
      </div>
      <div className="agent-chat-messages" ref={scrollRef} aria-busy={loading}>
        {loading && (
          <div className="centered-spinner" role="status" aria-label="Chargement de la conversation">
            <div className="spinner" />
          </div>
        )}
        {!loading && loadError && (
          <div className="error-banner" role="alert">
            {loadError}{' '}
            <button type="button" className="btn btn-sm" onClick={loadConversations}>Réessayer</button>
          </div>
        )}
        {!loading && !loadError && messages.length === 0 && (
          <div className="empty-state">
            <strong>Parlez à {profile.display_name}.</strong>
            <br />
            Posez une question, demandez « Retiens que… » pour proposer une mémoire, ou « Prépare un rapport… » pour
            obtenir un plan de mission à valider.
          </div>
        )}
        {!loading && messages.map((m) => (
          <div key={m.id} className={`agent-msg agent-msg-${m.role}`}>
            {m.role === 'assistant' ? <MarkdownMessage content={m.content} /> : m.content}
            {m.role === 'assistant' && m.sources.length > 0 && (
              <div className="agent-msg-sources">
                Sources : {m.sources.map((s) => s.title).filter(Boolean).slice(0, 5).join(' · ')}
              </div>
            )}
          </div>
        ))}
        {sending && (
          <div className="agent-msg agent-msg-assistant" aria-busy="true">
            <div className="typing-indicator"><span /><span /><span /></div>
          </div>
        )}
      </div>
      {error && <div className="error-banner" role="alert">{error}</div>}
      <div className="agent-chat-composer">
        <textarea className="input" rows={2} value={input} disabled={disabled || sending} aria-label="Message à votre agent"
          placeholder={disabled ? 'Agent suspendu' : 'Écrivez à votre agent…'} onChange={(e) => setInput(e.target.value)} onKeyDown={onKey} />
        <button type="button" className="btn btn-primary" onClick={() => void send()} disabled={disabled || sending || loading || !input.trim()}>
          <IconSend size={15} /> Envoyer
        </button>
      </div>
      <p className="agent-note">
        Les plans et les mémoires proposés ici ne s'appliquent qu'après votre validation dans les onglets Missions et Mémoire.
      </p>
    </section>
  )
}

// --- B4: missions ----------------------------------------------------------------------------------

function MissionsPanel({ disabled, onChange }: { disabled: boolean; onChange: () => void }) {
  const [missions, setMissions] = useState<AgentMission[] | null>(null)
  const [playbooks, setPlaybooks] = useState<AgentPlaybook[]>([])
  const [selected, setSelected] = useState<AgentMission | null>(null)
  const [request, setRequest] = useState('')
  const [playbookId, setPlaybookId] = useState('')
  const [planning, setPlanning] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [filter, setFilter] = useState<MissionGroup>('all')
  const keyRef = useRef<string | null>(null)
  const toast = useToast()

  const refresh = useCallback(async () => {
    try {
      const list = await listMissions()
      setMissions(list)
      setSelected((current) => (current ? list.find((m) => m.id === current.id) ?? current : current))
    } catch (err) {
      setError(errorText(err, 'Impossible de charger les missions.'))
      setMissions((m) => m ?? [])
    }
  }, [])

  useEffect(() => {
    listMissions().then(setMissions, (err) => {
      setError(errorText(err, 'Impossible de charger les missions.'))
      setMissions([])
    })
    listPlaybooks().then((list) => setPlaybooks(list.filter((p) => p.status === 'validated')), () => {})
  }, [])

  // While a mission is queued or running, follow it until it settles.
  const moving = missions?.some(isActiveMission) ?? false
  useEffect(() => {
    if (!moving) return
    const timer = setInterval(() => void refresh(), 4000)
    return () => clearInterval(timer)
  }, [moving, refresh])

  // Small screens stack the form, the list and the detail: bring the detail
  // into view when a mission is opened, and back to the list on request.
  const listRef = useRef<HTMLDivElement>(null)
  const detailRef = useRef<HTMLDivElement>(null)
  const reveal = (ref: { current: HTMLElement | null }) => {
    if (window.matchMedia?.('(max-width: 960px)').matches) {
      requestAnimationFrame(() => ref.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }))
    }
  }

  async function open(mission: AgentMission) {
    setSelected(mission)
    reveal(detailRef)
    try {
      setSelected(await getMission(mission.id))
    } catch {
      // the list entry is enough to show the plan
    }
  }

  async function plan(e: FormEvent) {
    e.preventDefault()
    if (!request.trim()) return
    setPlanning(true)
    setError(null)
    keyRef.current ??= newIdempotencyKey()
    try {
      const mission = await planMission(request.trim(), keyRef.current, playbookId || undefined)
      keyRef.current = null
      setRequest('')
      setPlaybookId('')
      await refresh()
      setSelected(mission)
      reveal(detailRef)
      onChange()
      toast('Plan proposé : vérifiez-le puis approuvez-le pour lancer la mission.', 'success')
    } catch (err) {
      setError(errorText(err, "L'agent n'a pas pu préparer de plan."))
    } finally {
      setPlanning(false)
    }
  }

  async function act(action: () => Promise<AgentMission>, done: string) {
    setError(null)
    try {
      const mission = await action()
      setSelected(await getMission(mission.id).catch(() => mission))
      await refresh()
      onChange()
      toast(done, 'success')
    } catch (err) {
      setError(errorText(err, 'Action impossible.'))
    }
  }

  const shown = (missions ?? []).filter((m) => filter === 'all' || missionGroup(m.status) === filter)

  return (
    <div className="agent-split">
      <div className="agent-split-side">
        <form className="card card-pad" onSubmit={plan}>
          <h2 className="agent-h2">Nouvelle mission</h2>
          <textarea className="input" rows={4} maxLength={4000} value={request} disabled={disabled || planning}
            placeholder="Ex. Prépare une synthèse des exigences de la consultation et des points de vigilance."
            aria-label="Demande de mission" onChange={(e) => setRequest(e.target.value)} />
          {playbooks.length > 0 && (
            <select className="input" style={{ marginTop: 8 }} value={playbookId} disabled={disabled || planning} aria-label="Processus validé"
              onChange={(e) => setPlaybookId(e.target.value)}>
              <option value="">Plan proposé par l'agent</option>
              {playbooks.map((p) => (
                <option key={p.id} value={p.id}>Processus : {p.name}</option>
              ))}
            </select>
          )}
          <button type="submit" className="btn btn-primary" style={{ marginTop: 10 }} disabled={disabled || planning || !request.trim()}>
            {planning ? 'Préparation du plan…' : 'Proposer un plan'}
          </button>
          <p className="agent-note">Le plan est proposé par le modèle local puis vérifié selon vos droits. Rien n'est exécuté sans votre validation.</p>
        </form>
        <div className="card agent-list" aria-label="Vos missions" ref={listRef}>
          <div className="mission-filters" role="group" aria-label="Filtrer les missions">
            {MISSION_GROUPS.map((g) => {
              const count = g.value === 'all' ? missions?.length ?? 0 : (missions ?? []).filter((m) => missionGroup(m.status) === g.value).length
              return (
                <button key={g.value} type="button" aria-pressed={filter === g.value} className="mission-filter" onClick={() => setFilter(g.value)}>
                  {g.label} <span>{count}</span>
                </button>
              )
            })}
          </div>
          {missions === null ? (
            <div className="centered-spinner"><div className="spinner" /></div>
          ) : missions.length === 0 ? (
            <div className="empty-state">Aucune mission pour le moment.</div>
          ) : shown.length === 0 ? (
            <div className="empty-state">Aucune mission dans ce filtre.</div>
          ) : (
            shown.map((m) => {
              const took = durationSinceApproval(m)
              return (
                <button key={m.id} type="button" className={`agent-list-item mission-list-item${selected?.id === m.id ? ' is-selected' : ''}`}
                  aria-current={selected?.id === m.id ? 'true' : undefined} onClick={() => void open(m)}>
                  <span className="mission-list-row">
                    <span className="agent-list-title">{m.title}</span>
                    <span className={`agent-status tone-${MISSION_STATUS[m.status].tone}`}>{MISSION_STATUS[m.status].label}</span>
                  </span>
                  <span className="mission-list-meta">
                    <time dateTime={m.created_at}>{formatDate(m.created_at)}</time>
                    {took !== null && <span title="De l'approbation à la fin, attente comprise">· {formatDuration(took)}</span>}
                  </span>
                  <span className="mission-list-excerpt">{requestExcerpt(m.request)}</span>
                </button>
              )
            })
          )}
        </div>
      </div>
      <div className="agent-split-main" ref={detailRef}>
        {error && <div className="error-banner" role="alert">{error}</div>}
        {selected ? (
          <MissionDetail key={selected.id} mission={selected} disabled={disabled} onBackToList={() => reveal(listRef)}
            onApprove={() => act(() => approveMission(selected.id), 'Plan approuvé : la mission est en file.')}
            onCancel={() => act(() => cancelMission(selected.id), selected.status === 'draft' ? 'Plan refusé.' : 'Annulation enregistrée.')}
            onSavePlaybook={async () => {
              setError(null)
              try {
                await saveMissionAsPlaybook(selected.id)
                onChange()
                return true
              } catch (err) {
                setError(errorText(err, "Impossible d'enregistrer ce processus."))
                return false
              }
            }} />
        ) : (
          <div className="card empty-state">Choisissez une mission ou décrivez-en une nouvelle.</div>
        )}
      </div>
    </div>
  )
}

function MissionDetail({ mission, disabled, onApprove, onCancel, onSavePlaybook, onBackToList }: {
  mission: AgentMission
  disabled: boolean
  onApprove: () => void
  onCancel: () => void
  /** Resolves to true once the playbook is saved. */
  onSavePlaybook: () => Promise<boolean>
  /** Small screens: back to the list above the detail. */
  onBackToList: () => void
}) {
  // Per mission: the key on <MissionDetail> resets it when another is opened.
  const [saved, setSaved] = useState(false)
  const [requestOpen, setRequestOpen] = useState(false)
  const status = MISSION_STATUS[mission.status]
  const running = executionDuration(mission)
  const sources = groupSources(mission)
  const steps = planStepStates(mission)
  const longRequest = mission.request.length > 220 || mission.request.split('\n').length > 3
  return (
    <article className="card card-pad mission-detail" aria-labelledby="mission-detail-title">
      <button type="button" className="btn btn-sm mission-back" onClick={onBackToList}>↑ Liste des missions</button>
      <div className="mission-head">
        <h2 className="agent-h2" id="mission-detail-title">{mission.title}</h2>
        <span className={`agent-status tone-${status.tone}`}>{mission.cancel_requested && mission.status === 'running' ? 'Annulation demandée' : status.label}</span>
      </div>
      <dl className="mission-meta">
        <div><dt>Créée</dt><dd>{formatDate(mission.created_at)}</dd></div>
        {mission.approved_at && <div><dt>Approuvée</dt><dd>{formatDate(mission.approved_at)}</dd></div>}
        {mission.finished_at && <div><dt>Terminée</dt><dd>{formatDate(mission.finished_at)}</dd></div>}
        {running !== null && <div><dt>Exécution</dt><dd>{formatDuration(running)}</dd></div>}
      </dl>

      <div className={`mission-request${longRequest && !requestOpen ? ' is-collapsed' : ''}`} id={`mission-request-${mission.id}`}>
        {mission.request}
      </div>
      {longRequest && (
        <button type="button" className="btn-link mission-request-toggle" aria-expanded={requestOpen}
          aria-controls={`mission-request-${mission.id}`} onClick={() => setRequestOpen(!requestOpen)}>
          {requestOpen ? 'Réduire la demande' : 'Voir la demande complète'}
        </button>
      )}

      <ol className="mission-progress" aria-label="Étapes enregistrées par le serveur">
        {missionProgress(mission).map((step) => (
          <li key={step.label} className={`progress-${step.state}`}>
            <span className="progress-dot" aria-hidden="true" />
            <span>{step.label}</span>
          </li>
        ))}
      </ol>

      <h3 className="agent-h3">Plan de traitement</h3>
      {steps ? (
        <p className="agent-note mission-plan-note">
          L'agent exécute ce plan étape par étape : chaque étape qui porte sur des documents fait sa propre recherche
          dans vos documents autorisés et rédige ses notes, puis le résultat final est rédigé à partir de tout ce qui a
          été lu.
        </p>
      ) : mission.status === 'draft' ? (
        <p className="agent-note mission-plan-note">
          L'approche proposée par l'agent. Après votre validation, il l'exécute étape par étape et vous suivez ici
          l'avancement de chaque étape.
        </p>
      ) : (
        <p className="agent-note mission-plan-note">
          Mission antérieure à l'exécution étape par étape : l'agent a recherché une fois dans vos documents autorisés
          puis rédigé le résultat ; les étapes n'ont pas été suivies une à une.
        </p>
      )}
      <ol className="mission-plan">
        {mission.plan.map((step, i) => {
          const s = steps?.[i]
          return (
            <li key={i} className={s ? `plan-step plan-step-${s.state}` : undefined}>
              <span className="plan-step-head">
                <strong>{step.title}</strong>
                {s && (
                  <span className={`plan-step-badge is-${s.state}`}>
                    {s.state === 'done'
                      ? s.mode === 'synthesis'
                        ? 'Intégrée à la synthèse'
                        : `Terminée · ${s.refs.length} extrait${s.refs.length > 1 ? 's' : ''}${s.newRefs === 0 ? ' déjà lu' + (s.refs.length > 1 ? 's' : '') : ''}`
                      : s.state === 'current' ? 'En cours…' : 'À venir'}
                  </span>
                )}
              </span>
              <span>{step.description}</span>
              {s?.notes && (
                <details className="plan-step-notes">
                  <summary>Notes de l'étape</summary>
                  <MarkdownMessage content={presentReport(s.notes)} />
                </details>
              )}
            </li>
          )
        })}
      </ol>
      {(canApprove(mission) || canCancel(mission)) && (
        <div className="mission-actions">
          {canApprove(mission) && (
            <button type="button" className="btn btn-primary" onClick={onApprove} disabled={disabled}>Approuver et lancer</button>
          )}
          {canCancel(mission) && (
            <button type="button" className="btn" onClick={onCancel}>
              {mission.status === 'draft' ? 'Refuser le plan' : 'Annuler la mission'}
            </button>
          )}
        </div>
      )}
      {mission.status === 'failed' && (
        <div className="error-banner">{MISSION_ERRORS[mission.error ?? ''] ?? "La mission n'a pas pu aboutir."}</div>
      )}
      {isActiveMission(mission) && (
        <div className="hint-banner" role="status">
          {mission.status === 'queued' ? 'Mission en attente : elle démarrera dès que le modèle sera libre.' : 'Mission en cours…'}
        </div>
      )}

      {mission.result && (
        <>
          <h3 className="agent-h3">Résultat</h3>
          <div className="mission-result"><MarkdownMessage content={presentReport(mission.result)} /></div>
          <MissionSources sources={sources} />
        </>
      )}

      {mission.status === 'completed' && (
        <div className="mission-actions">
          <button type="button" className="btn" onClick={() => void onSavePlaybook().then(setSaved)} disabled={saved}>
            {saved ? 'Processus enregistré' : 'Enregistrer comme processus'}
          </button>
        </div>
      )}

      {mission.events && (
        <section className="mission-timeline" aria-labelledby={`mission-timeline-${mission.id}`}>
          <h3 className="agent-h3" id={`mission-timeline-${mission.id}`}>Chronologie</h3>
          <ol>
            {missionTimeline(mission).map((entry, i) => (
              <li key={i}>
                <time dateTime={entry.at}>{formatDate(entry.at)}</time>
                <span>{entry.label}{entry.detail ? ` · ${entry.detail}` : ''}</span>
              </li>
            ))}
          </ol>
          {running !== null && <p className="agent-note">Durée d'exécution : {formatDuration(running)} (du démarrage au résultat).</p>}
        </section>
      )}
    </article>
  )
}

/** Verified sources apart from what was only consulted; a citation that
 * could not be checked is said so, never shown as confirmed. */
function MissionSources({ sources }: { sources: ReturnType<typeof groupSources> }) {
  const label = (s: MissionSource) => `[${s.ref}] ${s.relative_path || s.title || 'Document'}${s.page ? `, page ${s.page}` : ''}`
  if (!sources.checked) {
    return sources.consulted.length > 0 ? (
      <section className="mission-sources-block">
        <h3 className="agent-h3">Documents consultés</h3>
        <p className="agent-note">Mission antérieure à la vérification des sources : ces documents ont été récupérés, sans indiquer lesquels le résultat utilise.</p>
        <ul className="mission-sources">{sources.consulted.map((s) => <li key={s.ref}>{label(s)}</li>)}</ul>
      </section>
    ) : null
  }
  return (
    <>
      <section className="mission-sources-block" aria-labelledby="mission-sources-verified">
        <h3 className="agent-h3" id="mission-sources-verified">Sources utilisées et vérifiées</h3>
        {sources.verified.length > 0 ? (
          <ul className="mission-sources is-verified">{sources.verified.map((s) => <li key={s.ref}>{label(s)}</li>)}</ul>
        ) : (
          <p className="agent-note">Aucune source n'a pu être vérifiée pour ce résultat.</p>
        )}
      </section>
      {(sources.unverified.length > 0 || sources.unknownRefs.length > 0) && (
        <div className="hint-banner mission-sources-warning" role="note">
          {sources.unverified.length > 0 && (
            <p>Citées mais non vérifiées (le passage du résultat ne correspond pas au document) : {sources.unverified.map(label).join(', ')}.</p>
          )}
          {sources.unknownRefs.length > 0 && (
            <p>Références sans document correspondant : {sources.unknownRefs.map((n) => `[${n}]`).join(', ')}.</p>
          )}
        </div>
      )}
      {sources.consulted.length > 0 && (
        <details className="mission-sources-block mission-consulted">
          <summary>Documents consultés, non cités ({sources.consulted.length})</summary>
          <ul className="mission-sources">{sources.consulted.map((s) => <li key={s.ref}>{label(s)}</li>)}</ul>
        </details>
      )}
    </>
  )
}

// --- B3: memory ------------------------------------------------------------------------------------

function MemoryPanel({ disabled, onChange }: { disabled: boolean; onChange: () => void }) {
  const [memories, setMemories] = useState<AgentMemory[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [category, setCategory] = useState<MemoryCategory>('preferences')
  const [content, setContent] = useState('')

  const refresh = useCallback(() => {
    listMemories().then(setMemories, (err) => {
      setError(errorText(err, 'Impossible de charger vos mémoires.'))
      setMemories((m) => m ?? [])
    })
  }, [])
  useEffect(refresh, [refresh])

  async function run(action: () => Promise<unknown>) {
    setError(null)
    try {
      await action()
      refresh()
      onChange()
    } catch (err) {
      setError(errorText(err, 'Action impossible.'))
    }
  }

  const groups: { status: AgentMemory['status']; title: string; empty: string }[] = [
    { status: 'proposed', title: 'À valider', empty: "Aucune proposition en attente. L'agent en propose quand vous lui demandez « Retiens que… »." },
    { status: 'active', title: 'Mémoires actives', empty: 'Aucune mémoire active.' },
    { status: 'rejected', title: 'Refusées', empty: 'Aucune proposition refusée.' },
  ]

  return (
    <div className="agent-memory">
      <form className="card card-pad" onSubmit={(e) => { e.preventDefault(); if (content.trim()) void run(async () => { await createMemory(category, content.trim()); setContent('') }) }}>
        <h2 className="agent-h2">Ajouter une mémoire</h2>
        <p className="agent-note">Privée : visible de vous seul, y compris vis-à-vis du Directeur. Une mémoire n'ouvre aucun accès.</p>
        <div className="memory-add">
          <select className="input" value={category} onChange={(e) => setCategory(e.target.value as MemoryCategory)} aria-label="Catégorie">
            {Object.entries(MEMORY_CATEGORY_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
          <input className="input" maxLength={2000} value={content} placeholder="Ex. Mes rapports sont envoyés le lundi matin." aria-label="Mémoire"
            onChange={(e) => setContent(e.target.value)} />
          <button type="submit" className="btn btn-primary" disabled={!content.trim()}>Ajouter</button>
        </div>
      </form>
      {error && <div className="error-banner" role="alert">{error}</div>}
      {memories === null ? (
        <div className="centered-spinner"><div className="spinner" /></div>
      ) : (
        groups.map((g) => {
          const items = memories.filter((m) => m.status === g.status)
          return (
            <section key={g.status} className="memory-group" aria-label={g.title}>
              <h2 className="agent-h2">{g.title} <span className="agent-count">{items.length}</span></h2>
              {items.length === 0 ? <div className="card empty-state">{g.empty}</div> : items.map((m) => (
                <MemoryCard key={`${m.id}:${m.version}:${m.status}`} memory={m} disabled={disabled}
                  onApprove={(text, replaces) => run(() => approveMemory(m.id, {
                    ...(text !== m.content ? { content: text } : {}), ...(replaces?.length ? { replaces } : {}) }))}
                  onReject={() => run(() => rejectMemory(m.id))}
                  onEdit={(text) => run(() => editMemory(m.id, { content: text }))}
                  onDelete={() => { if (confirm('Supprimer définitivement cette mémoire et ses versions ?')) void run(() => deleteMemory(m.id)) }} />
              ))}
            </section>
          )
        })
      )}
    </div>
  )
}

function MemoryCard({ memory, disabled, onApprove, onReject, onEdit, onDelete }: {
  memory: AgentMemory
  disabled: boolean
  /** replaces: active memories this proposal takes the place of. */
  onApprove: (text: string, replaces?: string[]) => void
  onReject: () => void
  onEdit: (text: string) => void
  onDelete: () => void
}) {
  const [text, setText] = useState(memory.content)
  const [editing, setEditing] = useState(false)
  const [versions, setVersions] = useState<MemoryVersion[] | null>(null)

  return (
    <div className={`card memory-card memory-${memory.status}`}>
      <div className="memory-card-head">
        <span className="badge badge-system">{MEMORY_CATEGORY_LABELS[memory.category]}</span>
        <span className="agent-note">
          {memory.origin === 'agent' ? "Proposée par l'agent" : 'Ajoutée par vous'} · version {memory.version} · {formatDate(memory.updated_at)}
        </span>
      </div>
      {memory.status === 'proposed' || editing ? (
        <textarea className="input" rows={2} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} aria-label="Texte de la mémoire" />
      ) : (
        <p className="memory-text">{memory.content}</p>
      )}
      {memory.reason && memory.status !== 'active' && <p className="agent-note">Motif : {memory.reason}</p>}
      {memory.status === 'proposed' && memory.similar && memory.similar.length > 0 && (
        <div className="hint-banner memory-similar" role="note">
          <p>Ressemble à {memory.similar.length > 1 ? 'des mémoires déjà validées' : 'une mémoire déjà validée'} :</p>
          <ul>{memory.similar.map((s) => <li key={s.id}>« {s.content} »</li>)}</ul>
          <p>« Valider et remplacer » garde seulement la nouvelle ; l'ancienne passe dans « Refusées », avec son historique.</p>
        </div>
      )}
      <div className="memory-actions">
        {memory.status === 'proposed' && (
          <>
            <button type="button" className="btn btn-primary" disabled={disabled || !text.trim()} onClick={() => onApprove(text.trim())}>
              {text.trim() !== memory.content ? 'Corriger et valider' : 'Valider'}
            </button>
            {memory.similar && memory.similar.length > 0 && (
              <button type="button" className="btn" disabled={disabled || !text.trim()}
                onClick={() => onApprove(text.trim(), memory.similar!.map((s) => s.id))}>
                Valider et remplacer
              </button>
            )}
            <button type="button" className="btn" onClick={onReject}>Refuser</button>
          </>
        )}
        {memory.status === 'active' && !editing && <button type="button" className="btn" onClick={() => setEditing(true)}>Modifier</button>}
        {memory.status === 'active' && editing && (
          <>
            <button type="button" className="btn btn-primary" disabled={!text.trim()} onClick={() => { onEdit(text.trim()); setEditing(false) }}>Enregistrer (nouvelle version)</button>
            <button type="button" className="btn" onClick={() => { setText(memory.content); setEditing(false) }}>Annuler</button>
          </>
        )}
        {memory.version > 1 && (
          <button type="button" className="btn" onClick={() => (versions ? setVersions(null) : memoryVersions(memory.id).then(setVersions, () => {}))}>
            {versions ? 'Masquer les versions' : 'Versions'}
          </button>
        )}
        <button type="button" className="btn btn-danger-text" onClick={onDelete}>Supprimer</button>
      </div>
      {versions && (
        <ol className="memory-versions" reversed>
          {versions.map((v) => <li key={v.version}><span>v{v.version} · {v.author === 'agent' ? 'agent' : 'vous'} · {formatDate(v.created_at)}</span> {v.content}</li>)}
        </ol>
      )}
    </div>
  )
}

// --- B5: playbooks ---------------------------------------------------------------------------------

function PlaybooksPanel({ disabled, onChange, onUsed }: { disabled: boolean; onChange: () => void; onUsed: () => void }) {
  const [playbooks, setPlaybooks] = useState<AgentPlaybook[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const refresh = useCallback(() => {
    listPlaybooks().then(setPlaybooks, (err) => {
      setError(errorText(err, 'Impossible de charger vos processus.'))
      setPlaybooks((p) => p ?? [])
    })
  }, [])
  useEffect(refresh, [refresh])

  async function run(action: () => Promise<unknown>, after?: () => void) {
    setError(null)
    try {
      await action()
      refresh()
      onChange()
      after?.()
    } catch (err) {
      setError(errorText(err, 'Action impossible.'))
    }
  }

  if (playbooks === null) return <div className="centered-spinner"><div className="spinner" /></div>
  const sections: { status: AgentPlaybook['status']; title: string; empty: string }[] = [
    { status: 'proposed', title: 'Proposés par votre agent', empty: "Aucune proposition. L'agent en propose après plusieurs missions semblables terminées." },
    { status: 'validated', title: 'Processus validés', empty: "Aucun processus validé. Enregistrez une mission terminée comme processus." },
    { status: 'archived', title: 'Archivés', empty: 'Aucun processus archivé.' },
  ]
  return (
    <div className="agent-playbooks">
      {error && <div className="error-banner" role="alert">{error}</div>}
      {sections.map((section) => {
        const items = playbooks.filter((p) => p.status === section.status)
        return (
          <section key={section.status} aria-label={section.title}>
            <h2 className="agent-h2">{section.title} <span className="agent-count">{items.length}</span></h2>
            {items.length === 0 ? <div className="card empty-state">{section.empty}</div> : (
              <div className="playbook-grid">
                {items.map((p) => (
                  <div key={p.id} className="card card-pad playbook-card">
                    <div className="skill-card-head"><strong>{p.name}</strong><span className="agent-note">v{p.version}</span></div>
                    <p className="agent-note playbook-history">
                      {p.origin === 'agent' ? "Proposé par l'agent" : 'Créé par vous'} le {formatDate(p.created_at)}
                      {p.updated_at !== p.created_at ? ` · mis à jour le ${formatDate(p.updated_at)}` : ''}
                    </p>
                    {p.description && <p>{p.description}</p>}
                    <ol className="mission-plan">{p.steps.map((s, i) => <li key={i}><strong>{s.title}</strong></li>)}</ol>
                    {p.references.length > 0 && <p className="agent-note">Sources de référence : {p.references.map((r) => r.title).join(', ')}</p>}
                    <div className="memory-actions">
                      {p.status === 'proposed' && <button type="button" className="btn btn-primary" disabled={disabled} onClick={() => run(() => validatePlaybook(p.id))}>Valider</button>}
                      {p.status === 'validated' && (
                        <button type="button" className="btn btn-primary" disabled={disabled}
                          onClick={() => run(() => planMission(p.name, newIdempotencyKey(), p.id), onUsed)}>Utiliser</button>
                      )}
                      {p.status !== 'archived' && <button type="button" className="btn" onClick={() => run(() => archivePlaybook(p.id))}>{p.status === 'proposed' ? 'Refuser' : 'Archiver'}</button>}
                      {p.status === 'archived' && <button type="button" className="btn btn-danger-text" onClick={() => run(() => deletePlaybook(p.id))}>Supprimer</button>}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        )
      })}
    </div>
  )
}

// --- activity --------------------------------------------------------------------------------------

function ActivityPanel({ activity, onRefresh }: { activity: AgentActivity | null; onRefresh: () => void }) {
  if (!activity) return <div className="centered-spinner"><div className="spinner" /></div>
  const tiles: [string, number, string][] = [
    ['Plans à valider', activity.draft_missions, '#missions'],
    ['Mémoires à valider', activity.pending_memories, '#memoire'],
    ['Processus proposés', activity.pending_playbooks, '#processus'],
  ]
  return (
    <div>
      <div className="agent-tiles">
        {tiles.map(([label, value, hash]) => (
          <a key={label} className="card agent-tile" href={hash}><span className="agent-tile-value">{value}</span><span>{label}</span></a>
        ))}
      </div>
      <section className="card card-pad" aria-label="Historique">
        <div className="mission-head"><h2 className="agent-h2">Historique des missions</h2><button type="button" className="btn" onClick={onRefresh}>Actualiser</button></div>
        {activity.items.length === 0 ? (
          <div className="empty-state">Aucune activité pour le moment.</div>
        ) : (
          <ul className="activity-list">
            {activity.items.map((item, i) => (
              <li key={i}><span className="activity-when">{formatDate(item.created_at)}</span> <strong>{item.label}</strong> — {item.target}</li>
            ))}
          </ul>
        )}
      </section>
    </div>
  )
}
