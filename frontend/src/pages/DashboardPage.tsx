import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Bar, BarChart, ResponsiveContainer, Tooltip, XAxis } from 'recharts'
import { useAuth } from '../context/AuthContext'
import { emailAccounts, getLlmStatus, getVisionStatus, listConversations, listDocuments, type EmailAccount } from '../api/endpoints'
import { ConfidentialityBadge } from '../components/Badges'
import { IconArrowRight, IconChat, IconDocument, IconPlug, IconShield } from '../components/Icons'
import { dailyActivity, relativeDate } from '../lib/dashboard'
import { countByStatus, statusGroup } from '../lib/documentStatus'
import type { ConversationSummary, DocumentSummary, LlmStatus, VisionStatus } from '../types'

const TODAY = new Date().toLocaleDateString('fr-FR', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })

type Health = 'ok' | 'warn' | 'error' | 'unknown'

export function DashboardPage() {
  const { user } = useAuth()
  const navigate = useNavigate()
  const [documents, setDocuments] = useState<DocumentSummary[] | null>(null)
  const [conversations, setConversations] = useState<ConversationSummary[] | null>(null)
  const [accounts, setAccounts] = useState<EmailAccount[] | null>(null)
  const [llm, setLlm] = useState<LlmStatus | null>(null)
  const [vision, setVision] = useState<VisionStatus | null>(null)

  useEffect(() => {
    // Each panel loads on its own: one slow or failing service never blanks the page.
    listDocuments().then(setDocuments, () => setDocuments([]))
    listConversations().then(setConversations, () => setConversations([]))
    emailAccounts().then((r) => setAccounts(r.accounts), () => setAccounts([]))
    getLlmStatus().then(setLlm, () => setLlm(null))
    getVisionStatus().then(setVision, () => setVision(null))
  }, [])

  const activity = useMemo(() => dailyActivity(conversations ?? []), [conversations])

  if (!user) return null

  const { indexed, processing, failed } = countByStatus(documents ?? [])
  const weekConversations = activity.slice(-7).reduce((sum, d) => sum + d.count, 0)
  const activeAccounts = accounts?.filter((a) => a.is_enabled && a.status === 'connected').length ?? 0
  const recentDocuments = [...(documents ?? [])]
    .sort((a, b) => b.created_at.localeCompare(a.created_at))
    .slice(0, 5)

  const llmHealth: Health = !llm ? 'unknown' : llm.status === 'ready' ? 'ok' : llm.status === 'loading' ? 'warn' : 'error'
  const visionHealth: Health = !vision
    ? 'unknown'
    : vision.status === 'ready'
      ? 'ok'
      : vision.status === 'unavailable'
        ? 'error'
        : 'warn'
  const accountsInError = accounts?.filter((a) => a.is_enabled && a.error).length ?? 0
  const emailHealth: Health = accounts === null ? 'unknown' : accountsInError > 0 ? 'warn' : activeAccounts > 0 ? 'ok' : 'unknown'

  return (
    <div className="page dashboard-page">
      <div className="page-header toolbar">
        <div>
          <h1>Bonjour, {user.full_name.split(' ')[0]}</h1>
          <p style={{ textTransform: 'none' }}>
            <span style={{ textTransform: 'capitalize' }}>{TODAY}</span> · Voici l'activité de votre espace ORBIT AI.
          </p>
        </div>
        <div className="toolbar-actions">
          <Link to="/documents" className="btn">
            <IconDocument size={16} /> Documents
          </Link>
          <button type="button" className="btn btn-primary" onClick={() => navigate('/chat')}>
            <IconChat size={16} /> Nouvelle conversation
          </button>
        </div>
      </div>

      <div className="kpi-grid">
        <Kpi
          to="/documents"
          icon={<IconDocument size={17} />}
          label="Documents accessibles"
          value={documents?.length}
          detail={
            documents && (
              <>
                {indexed} indexés{processing > 0 && ` · ${processing} en cours`}
                {failed > 0 && <span className="kpi-detail-warn"> · {failed} en échec</span>}
              </>
            )
          }
        />
        <Kpi
          to="/chat"
          icon={<IconChat size={17} />}
          label="Conversations"
          value={conversations?.length}
          detail={conversations && `${weekConversations} ces 7 derniers jours`}
        />
        <Kpi
          to="/connectivity"
          icon={<IconPlug size={17} />}
          label="Intégrations connectées"
          value={accounts === null ? undefined : activeAccounts}
          detail={accounts && (accounts.length === 0 ? 'Aucune boîte mail connectée' : `${accounts.length} compte(s) email`)}
        />
        <Kpi
          to={user.role === 'DIRECTOR' ? '/permissions' : '/profile'}
          icon={<IconShield size={17} />}
          label="Niveau d'accès"
          value={<ConfidentialityBadge level={user.max_confidentiality} />}
          detail={`${user.allowed_tools.length} outils IA autorisés`}
        />
      </div>

      <div className="dashboard-grid">
        <section className="card dash-panel dash-activity" aria-labelledby="dash-activity">
          <div className="card-header">
            <h2 id="dash-activity">Activité de l'assistant</h2>
            <span className="muted-sm">14 derniers jours</span>
          </div>
          <div className="dash-chart">
            {conversations === null ? (
              <span className="skeleton" style={{ height: '100%' }} />
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={activity} margin={{ top: 8, right: 4, bottom: 0, left: 4 }}>
                  <XAxis dataKey="day" tickLine={false} axisLine={false} interval={1} tick={{ fontSize: 11, fill: '#98a2b3' }} />
                  <Tooltip
                    cursor={{ fill: 'color-mix(in srgb, var(--accent) 8%, transparent)' }}
                    formatter={(value) => [value, 'Conversations']}
                    contentStyle={{ borderRadius: 8, border: '1px solid #e4e7ec', fontSize: 12 }}
                  />
                  <Bar dataKey="count" fill="var(--accent)" radius={[4, 4, 0, 0]} maxBarSize={28} />
                </BarChart>
              </ResponsiveContainer>
            )}
          </div>
        </section>

        <section className="card dash-panel" aria-labelledby="dash-health">
          <div className="card-header">
            <h2 id="dash-health">État des services</h2>
          </div>
          <ul className="health-list">
            <HealthRow label="Modèle IA" detail={llm ? `${llm.model} · ${llm.message}` : 'État inconnu'} health={llmHealth} />
            <HealthRow
              label="Analyse d'images"
              detail={vision ? `${vision.model} · ${VISION_LABEL[vision.status] ?? vision.status}` : 'État inconnu'}
              health={visionHealth}
            />
            <HealthRow
              label="Recherche documentaire"
              detail={documents === null ? 'Vérification…' : `${indexed} documents interrogeables`}
              health={documents === null ? 'unknown' : 'ok'}
            />
            <HealthRow
              label="Messagerie"
              detail={
                accounts === null
                  ? 'Vérification…'
                  : accountsInError > 0
                    ? `${accountsInError} compte(s) à reconnecter`
                    : activeAccounts > 0
                      ? `${activeAccounts} compte(s) actif(s)`
                      : 'Non connectée'
              }
              health={emailHealth}
            />
          </ul>
        </section>

        <section className="card dash-panel" aria-labelledby="dash-recent">
          <div className="card-header">
            <h2 id="dash-recent">Conversations récentes</h2>
            <Link to="/chat" className="link-subtle">
              Tout voir <IconArrowRight size={14} />
            </Link>
          </div>
          <ListBody
            loading={conversations === null}
            empty={conversations?.length === 0}
            emptyText="Aucune conversation pour le moment — posez votre première question."
          >
            {(conversations ?? []).slice(0, 5).map((c) => (
              <button key={c.id} type="button" className="list-row" onClick={() => navigate('/chat')}>
                <span className="list-row-icon">
                  <IconChat size={15} />
                </span>
                <span className="list-row-main">
                  <span className="list-row-title">{c.title}</span>
                </span>
                <span className="list-row-meta">{relativeDate(c.created_at)}</span>
              </button>
            ))}
          </ListBody>
        </section>

        <section className="card dash-panel" aria-labelledby="dash-docs">
          <div className="card-header">
            <h2 id="dash-docs">Documents récents</h2>
            <Link to="/documents" className="link-subtle">
              Tout voir <IconArrowRight size={14} />
            </Link>
          </div>
          <ListBody loading={documents === null} empty={recentDocuments.length === 0} emptyText="Aucun document accessible pour le moment.">
            {recentDocuments.map((d) => (
              <Link key={d.id} to={`/documents?q=${encodeURIComponent(d.title)}`} className="list-row">
                <span className="list-row-icon">
                  <IconDocument size={15} />
                </span>
                <span className="list-row-main">
                  <span className="list-row-title">{d.title}</span>
                  <span className="list-row-sub">
                    {d.department} · {relativeDate(d.created_at)}
                  </span>
                </span>
                <DocStatus status={d.status} />
              </Link>
            ))}
          </ListBody>
        </section>
      </div>
    </div>
  )
}

const VISION_LABEL: Record<string, string> = {
  ready: 'prêt',
  loading: 'chargement',
  unavailable: 'indisponible',
  disabled: 'en veille',
}

function Kpi({ to, icon, label, value, detail }: { to: string; icon: ReactNode; label: string; value: ReactNode; detail?: ReactNode }) {
  return (
    <Link to={to} className="kpi-card">
      <div className="kpi-head">
        <span className="kpi-label">{label}</span>
        <span className="kpi-icon">{icon}</span>
      </div>
      <div className="kpi-value">{value ?? <span className="skeleton" style={{ width: 56, height: 26 }} />}</div>
      <div className="kpi-detail">{detail ?? <span className="skeleton" style={{ width: 120, height: 12 }} />}</div>
    </Link>
  )
}

function HealthRow({ label, detail, health }: { label: string; detail: string; health: Health }) {
  const text = { ok: 'Opérationnel', warn: 'Attention', error: 'Indisponible', unknown: '—' }[health]
  return (
    <li className="health-row">
      <div style={{ minWidth: 0 }}>
        <div className="health-label">{label}</div>
        <div className="health-detail" title={detail}>
          {detail}
        </div>
      </div>
      <span className={`status${health === 'unknown' ? '' : ` status-${health}`}`}>{text}</span>
    </li>
  )
}

function DocStatus({ status }: { status: string }) {
  const group = statusGroup(status)
  if (group === 'indexed') return <span className="pill pill-ok">Indexé</span>
  if (group === 'failed') return <span className="pill pill-error">Échec</span>
  return <span className="pill pill-pending">En cours</span>
}

function ListBody({ loading, empty, emptyText, children }: { loading: boolean; empty: boolean; emptyText: string; children: ReactNode }) {
  if (loading)
    return (
      <div className="list-skeleton">
        {[0, 1, 2].map((i) => (
          <span key={i} className="skeleton" style={{ height: 18 }} />
        ))}
      </div>
    )
  if (empty) return <div className="empty-state">{emptyText}</div>
  return <div className="list-body">{children}</div>
}
