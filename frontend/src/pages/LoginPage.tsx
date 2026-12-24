import { useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'
import { IconLock, IconShield, IconSparkle, IconAudit } from '../components/Icons'

const PILLARS = [
  { icon: IconSparkle, title: 'Intelligence', text: 'Un modèle IA local qui répond à partir de vos documents.' },
  { icon: IconShield, title: 'Sécurité', text: 'Chaque accès est filtré selon votre rôle, côté serveur.' },
  { icon: IconAudit, title: 'Traçabilité', text: 'Chaque accès et chaque refus est journalisé.' },
]

export function LoginPage() {
  const { login, error } = useAuth()
  const navigate = useNavigate()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [localError, setLocalError] = useState<string | null>(null)

  async function handleSubmit(e: FormEvent) {
    e.preventDefault()
    setSubmitting(true)
    setLocalError(null)
    try {
      await login(username, password)
      navigate('/')
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : 'Échec de la connexion.')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="login-screen">
      <aside className="login-aside" aria-hidden="true">
        <div className="login-aside-inner">
          <div className="login-aside-mark">ORBIT AI</div>
          <h2 className="login-aside-title">L'assistant IA privé de votre entreprise.</h2>
          <ul className="login-pillars">
            {PILLARS.map((p) => (
              <li key={p.title}>
                <span className="login-pillar-icon">
                  <p.icon size={17} />
                </span>
                <span>
                  <strong>{p.title}</strong>
                  <span>{p.text}</span>
                </span>
              </li>
            ))}
          </ul>
        </div>
      </aside>

      <main className="login-main">
        <div className="login-card">
          <div className="login-brand">
            <img src="/logo-orbit.png" alt="ORBIT" />
            <h1 className="login-title">Connexion</h1>
            <div className="login-sub">Accès réservé aux employés authentifiés.</div>
          </div>

          {(localError || error) && (
            <div className="error-banner" role="alert">
              {localError || error}
            </div>
          )}

          <form onSubmit={handleSubmit}>
            <div className="field">
              <label className="field-label" htmlFor="username">
                Identifiant
              </label>
              <input
                id="username"
                className="input input-lg"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                autoComplete="username"
                autoFocus
                required
              />
            </div>
            <div className="field">
              <label className="field-label" htmlFor="password">
                Mot de passe
              </label>
              <input
                id="password"
                type="password"
                className="input input-lg"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete="current-password"
                required
              />
            </div>
            <button className="btn btn-primary btn-lg" type="submit" disabled={submitting} style={{ width: '100%' }}>
              {submitting ? 'Connexion…' : 'Se connecter'}
            </button>
          </form>
          <p className="login-foot">
            <IconLock size={13} /> Données traitées localement, sur l'infrastructure de l'entreprise.
          </p>
        </div>
      </main>
    </div>
  )
}
