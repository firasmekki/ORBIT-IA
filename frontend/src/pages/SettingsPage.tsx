import { useState, type FormEvent } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { updateMe } from '../api/endpoints'
import { useAuth } from '../context/AuthContext'
import { RoleBadge } from '../components/Badges'
import { EmailIntegrationsPanel } from '../components/EmailIntegrationsPanel'
import { IconLock } from '../components/Icons'

const INTEGRATIONS_HASH = '#integrations'

/** Paramètres: "Mon compte" for everyone; "Intégrations" (#integrations) for
 * the Director only - for other roles the tab does not exist and the
 * administration component is never mounted (no administration request). */
export function SettingsPage() {
  const { user } = useAuth()
  const location = useLocation()
  const navigate = useNavigate()
  if (!user) return null
  const director = user.role === 'DIRECTOR'
  const wantsIntegrations = location.hash === INTEGRATIONS_HASH
  const tab = director && wantsIntegrations ? 'integrations' : 'account'

  return (
    <div className="page settings-page">
      <div className="page-header">
        <h1>Paramètres</h1>
        <p>{director
          ? 'Vos informations personnelles et la configuration des intégrations du serveur.'
          : 'Gérez vos informations personnelles et votre mot de passe. Le rôle et les accès sont gérés par le Directeur.'}</p>
      </div>
      {director && <div className="settings-tabs" role="tablist" aria-label="Sections des paramètres">
        <button type="button" role="tab" id="settings-tab-account" aria-selected={tab === 'account'} aria-controls="settings-panel-account"
          className={`settings-tab${tab === 'account' ? ' is-active' : ''}`} onClick={() => navigate({ hash: '' })}>Mon compte</button>
        <button type="button" role="tab" id="settings-tab-integrations" aria-selected={tab === 'integrations'} aria-controls="settings-panel-integrations"
          className={`settings-tab${tab === 'integrations' ? ' is-active' : ''}`} onClick={() => navigate({ hash: INTEGRATIONS_HASH })}>Intégrations</button>
      </div>}
      {!director && wantsIntegrations && <div className="hint-banner" role="note">
        La section Intégrations est réservée au rôle Directeur.</div>}
      {tab === 'integrations'
        ? <div role="tabpanel" id="settings-panel-integrations" aria-labelledby="settings-tab-integrations"><EmailIntegrationsPanel /></div>
        : <div role={director ? 'tabpanel' : undefined} id="settings-panel-account" aria-labelledby={director ? 'settings-tab-account' : undefined}>
          <AccountSettings />
        </div>}
    </div>
  )
}

function AccountSettings() {
  const { user, refreshUser } = useAuth()
  const [fullName, setFullName] = useState(user?.full_name ?? '')
  const [email, setEmail] = useState(user?.email ?? '')
  const [profileSaving, setProfileSaving] = useState(false)
  const [profileError, setProfileError] = useState<string | null>(null)
  const [profileSaved, setProfileSaved] = useState(false)

  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [passwordSaving, setPasswordSaving] = useState(false)
  const [passwordError, setPasswordError] = useState<string | null>(null)
  const [passwordSaved, setPasswordSaved] = useState(false)

  if (!user) return null

  async function saveProfile(e: FormEvent) {
    e.preventDefault()
    setProfileSaving(true)
    setProfileError(null)
    setProfileSaved(false)
    try {
      await updateMe({ full_name: fullName, email })
      await refreshUser()
      setProfileSaved(true)
    } catch (err) {
      setProfileError(err instanceof Error ? err.message : 'Impossible de mettre à jour le profil.')
    } finally {
      setProfileSaving(false)
    }
  }

  async function savePassword(e: FormEvent) {
    e.preventDefault()
    setPasswordSaving(true)
    setPasswordError(null)
    setPasswordSaved(false)
    try {
      await updateMe({ current_password: currentPassword, new_password: newPassword })
      setCurrentPassword('')
      setNewPassword('')
      setPasswordSaved(true)
    } catch (err) {
      setPasswordError(err instanceof Error ? err.message : 'Impossible de changer le mot de passe.')
    } finally {
      setPasswordSaving(false)
    }
  }

  return (
    <>
      <div className="card card-pad" style={{ marginBottom: 20, maxWidth: 480 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 16 }}>
          <h3 style={{ margin: 0 }}>Profil</h3>
          <RoleBadge role={user.role} />
        </div>
        {profileError && <div className="error-banner">{profileError}</div>}
        {profileSaved && <div className="hint-banner">Profil mis à jour.</div>}
        <form onSubmit={saveProfile}>
          <div className="field">
            <label className="field-label">Nom complet</label>
            <input className="input" value={fullName} onChange={(e) => setFullName(e.target.value)} required />
          </div>
          <div className="field">
            <label className="field-label">Email</label>
            <input type="email" className="input" value={email} onChange={(e) => setEmail(e.target.value)} required />
          </div>
          <button className="btn btn-primary" type="submit" disabled={profileSaving}>
            {profileSaving ? 'Enregistrement…' : 'Enregistrer'}
          </button>
        </form>
      </div>

      <div className="card card-pad" style={{ maxWidth: 480 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 16 }}>
          <IconLock size={17} style={{ color: 'var(--accent)' }} />
          <h3 style={{ margin: 0 }}>Mot de passe</h3>
        </div>
        {passwordError && <div className="error-banner">{passwordError}</div>}
        {passwordSaved && <div className="hint-banner">Mot de passe changé avec succès.</div>}
        <form onSubmit={savePassword}>
          <div className="field">
            <label className="field-label">Mot de passe actuel</label>
            <input
              type="password"
              className="input"
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
              required
            />
          </div>
          <div className="field">
            <label className="field-label">Nouveau mot de passe</label>
            <input
              type="password"
              className="input"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              minLength={8}
              required
            />
          </div>
          <button className="btn btn-primary" type="submit" disabled={passwordSaving}>
            {passwordSaving ? 'Changement…' : 'Changer le mot de passe'}
          </button>
        </form>
      </div>
    </>
  )
}
