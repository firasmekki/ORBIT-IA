import { useEffect, useState, type ComponentType } from 'react'
import { useNavigate } from 'react-router-dom'
import { adminListAlerts, adminMarkAlertRead, adminMarkAllAlertsRead } from '../api/endpoints'
import { RoleBadge } from '../components/Badges'
import { IconChat, IconDocument, IconTrash } from '../components/Icons'
import type { AlertOut, AlertType } from '../types'

const TYPE_LABELS: Record<AlertType, string> = {
  CHAT_ACCESS_DENIED: 'Assistant IA — accès refusé',
  DOCUMENT_ACCESS_DENIED: 'Document — accès refusé',
  HISTORY_CONVERSATION_DELETED: 'Conversation supprimée',
  HISTORY_ALL_DELETED: 'Historique supprimé',
}

const TYPE_ICONS: Record<AlertType, ComponentType<{ size?: number }>> = {
  CHAT_ACCESS_DENIED: IconChat,
  DOCUMENT_ACCESS_DENIED: IconDocument,
  HISTORY_CONVERSATION_DELETED: IconTrash,
  HISTORY_ALL_DELETED: IconTrash,
}

// CHAT_ACCESS_DENIED/DOCUMENT_ACCESS_DENIED are genuine policy refusals
// (deny-red, by design); the two HISTORY_* types are informational/
// traceability events, not security denials, so they get the neutral
// "system" tone instead of red - a Director shouldn't read every entry in
// this list as an intrusion attempt.
const TYPE_ICON_TONE: Record<AlertType, string> = {
  CHAT_ACCESS_DENIED: 'chat',
  DOCUMENT_ACCESS_DENIED: 'doc',
  HISTORY_CONVERSATION_DELETED: '',
  HISTORY_ALL_DELETED: '',
}

const TYPE_BADGE_CLASS: Record<AlertType, string> = {
  CHAT_ACCESS_DENIED: 'badge-deny',
  DOCUMENT_ACCESS_DENIED: 'badge-deny',
  HISTORY_CONVERSATION_DELETED: 'badge-system',
  HISTORY_ALL_DELETED: 'badge-system',
}

const HISTORY_ALERT_TYPES = new Set<AlertType>(['HISTORY_CONVERSATION_DELETED', 'HISTORY_ALL_DELETED'])

// Same reading as the tones above: a refused access is a security event
// (high), a deleted history a traceability one (medium).
const SEVERITY: Record<AlertType, 'high' | 'medium'> = {
  CHAT_ACCESS_DENIED: 'high',
  DOCUMENT_ACCESS_DENIED: 'high',
  HISTORY_CONVERSATION_DELETED: 'medium',
  HISTORY_ALL_DELETED: 'medium',
}
const SEVERITY_LABEL = { high: 'Élevée', medium: 'Moyenne' }

type Category = '' | 'access' | 'history'
const CATEGORIES: { value: Category; label: string }[] = [
  { value: '', label: 'Toutes' },
  { value: 'access', label: 'Accès refusés' },
  { value: 'history', label: 'Suppressions' },
]

const PAGE_SIZE = 30

export function AlertsPage() {
  const navigate = useNavigate()
  const [items, setItems] = useState<AlertOut[]>([])
  const [total, setTotal] = useState(0)
  const [unreadCount, setUnreadCount] = useState(0)
  const [unreadOnly, setUnreadOnly] = useState(false)
  const [loading, setLoading] = useState(true)
  const [offset, setOffset] = useState(0)
  const [category, setCategory] = useState<Category>('')
  const shown = items.filter(
    (a) => !category || (category === 'history') === HISTORY_ALERT_TYPES.has(a.alert_type),
  )

  useEffect(() => {
    load(0, unreadOnly)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [unreadOnly])

  async function load(nextOffset: number, currentUnreadOnly: boolean) {
    setLoading(true)
    try {
      const page = await adminListAlerts({ limit: PAGE_SIZE, offset: nextOffset, unread_only: currentUnreadOnly })
      if (nextOffset === 0) setItems(page.items)
      else setItems((prev) => [...prev, ...page.items])
      setTotal(page.total)
      setUnreadCount(page.unread_count)
      setOffset(nextOffset)
    } finally {
      setLoading(false)
    }
  }

  async function markRead(alert: AlertOut) {
    if (alert.is_read) return
    setItems((prev) => prev.map((a) => (a.id === alert.id ? { ...a, is_read: true } : a)))
    setUnreadCount((c) => Math.max(0, c - 1))
    try {
      await adminMarkAlertRead(alert.id)
    } catch {
      load(0, unreadOnly)
    }
  }

  async function markAllRead() {
    await adminMarkAllAlertsRead()
    load(0, unreadOnly)
  }

  return (
    <div className="page">
      <div className="page-header toolbar">
        <div>
          <h1>Alertes</h1>
          <p>
            Chaque tentative d'accès hors périmètre — via l'assistant IA ou directement — et chaque suppression
            d'historique.
          </p>
        </div>
        {unreadCount > 0 && (
          <button className="btn btn-primary" onClick={markAllRead}>
            Tout marquer comme lu ({unreadCount})
          </button>
        )}
      </div>

      <div className="alert-filters">
        <div className="segmented" role="group" aria-label="Catégorie">
          {CATEGORIES.map((c) => (
            <button key={c.label} type="button" aria-pressed={category === c.value} onClick={() => setCategory(c.value)}>
              {c.label}
            </button>
          ))}
        </div>
        <div className="segmented" role="group" aria-label="État">
          <button type="button" aria-pressed={!unreadOnly} onClick={() => setUnreadOnly(false)}>
            Toutes
          </button>
          <button type="button" aria-pressed={unreadOnly} onClick={() => setUnreadOnly(true)}>
            Non lues
          </button>
        </div>
        <span className="muted-sm">
          {total} alerte{total > 1 ? 's' : ''} · {unreadCount} non lue{unreadCount > 1 ? 's' : ''}
        </span>
      </div>

      <div className="alert-list">
        {shown.map((alert) => {
          const Icon = TYPE_ICONS[alert.alert_type] ?? IconDocument
          const tone = TYPE_ICON_TONE[alert.alert_type] ?? 'doc'
          const badgeClass = TYPE_BADGE_CLASS[alert.alert_type] ?? 'badge-deny'
          const severity = SEVERITY[alert.alert_type] ?? 'high'
          return (
            <div
              key={alert.id}
              role="button"
              tabIndex={0}
              aria-label={`${alert.title}${alert.is_read ? '' : ' (non lue)'}`}
              className={`alert-item severity-${severity}${alert.is_read ? '' : ' unread'}`}
              onClick={() => markRead(alert)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') markRead(alert)
              }}
            >
              <div className={`alert-item-icon${tone ? ` ${tone}` : ''}`}>
                <Icon size={16} />
              </div>
              <div style={{ minWidth: 0, flex: 1 }}>
                <div className="alert-item-top">
                  <span className={`severity severity-${severity}`}>{SEVERITY_LABEL[severity]}</span>
                  <span className={`badge ${badgeClass}`}>{TYPE_LABELS[alert.alert_type] ?? alert.alert_type}</span>
                  {alert.role && <RoleBadge role={alert.role} />}
                  {!alert.is_read && <span className="unread-dot" aria-hidden="true" />}
                  <span className="alert-item-time">{new Date(alert.created_at).toLocaleString('fr-FR')}</span>
                </div>
                <div className="alert-item-title">{alert.title}</div>
                <div className="alert-item-desc">{alert.description}</div>
                {HISTORY_ALERT_TYPES.has(alert.alert_type) && alert.audit_log_id && (
                  <button
                    type="button"
                    className="btn btn-sm"
                    style={{ marginTop: 8 }}
                    onClick={(e) => {
                      e.stopPropagation()
                      navigate('/audit')
                    }}
                  >
                    Voir la traçabilité
                  </button>
                )}
              </div>
            </div>
          )
        })}
        {!loading && shown.length === 0 && <div className="empty-state card">Aucune alerte pour ce filtre.</div>}
        {loading && (
          <div className="centered-spinner">
            <div className="spinner" />
          </div>
        )}
      </div>

      {items.length < total && !loading && (
        <div style={{ textAlign: 'center', marginTop: 16 }}>
          <button className="btn" onClick={() => load(offset + PAGE_SIZE, unreadOnly)}>
            Charger plus
          </button>
        </div>
      )}
    </div>
  )
}
