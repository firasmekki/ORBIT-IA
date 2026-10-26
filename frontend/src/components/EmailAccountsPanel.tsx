import { useEffect, useState } from 'react'
import {
  disconnectEmailAccount, emailAccounts, readEmailMessage, refreshEmailAccountStatus, searchEmailAccount,
  startEmailOAuth, testEmailAccount, updateEmailAccount,
  type EmailAccount, type EmailListItem, type EmailProviderId, type EmailProviderStatus,
} from '../api/endpoints'
import {
  PROVIDER_LABEL, PROVIDER_TITLE, TOKEN_STATE_LABEL, accountBadge, formatBytes, formatEmailDate,
  oauthOutcomeMessage, originMismatch, providerCard, safeExternalLink, senderLabel,
} from '../lib/emailAccounts'

type Reader = Awaited<ReturnType<typeof readEmailMessage>>['message']

const MARK: Record<string, string> = { gmail: 'G', outlook: 'O', yahoo: 'Y' }

/** "Comptes email personnels": each user connects their own Gmail / Outlook
 * mailbox through the provider's OAuth consent, read-only. Yahoo is shown
 * unavailable until Yahoo grants developer access. */
export function EmailAccountsPanel() {
  const [accounts, setAccounts] = useState<EmailAccount[]>([])
  const [providers, setProviders] = useState<EmailProviderStatus[]>([])
  const [loaded, setLoaded] = useState(false)
  const [busy, setBusy] = useState(false)
  // ?email_oauth=<code>&provider=<p>: where the provider's redirect lands (a code, never a provider message)
  const [returned] = useState(() => {
    const params = new URLSearchParams(window.location.search)
    const provider = params.get('provider')
    return oauthOutcomeMessage(params.get('email_oauth'), provider ? PROVIDER_LABEL[provider] : undefined)
  })
  const [error, setError] = useState<string | null>(returned && !returned.ok ? returned.text : null)
  const [notice, setNotice] = useState<string | null>(returned?.ok ? returned.text : null)
  const [selected, setSelected] = useState('')
  const [filters, setFilters] = useState({ text: '', from: '', since: '', unread_only: false })
  const [hits, setHits] = useState<EmailListItem[]>([])
  const [cursor, setCursor] = useState<string | null>(null)
  const [reader, setReader] = useState<Reader | null>(null)

  async function reload() {
    const result = await emailAccounts()
    setAccounts(result.accounts)
    setProviders(result.providers)
    setLoaded(true)
    setSelected((current) => current && result.accounts.some((a) => a.id === current)
      ? current : result.accounts.find((a) => a.is_primary)?.id ?? result.accounts[0]?.id ?? '')
  }

  useEffect(() => {
    if (new URLSearchParams(window.location.search).has('email_oauth')) {
      window.history.replaceState({}, '', window.location.pathname)
    }
    void reload().catch((e) => setError(e instanceof Error ? e.message : 'Comptes email indisponibles.'))
  }, [])

  async function run<T>(action: () => Promise<T>, after?: (value: T) => void) {
    setBusy(true); setError(null); setNotice(null)
    try { after?.(await action()) }
    catch (e) { setError(e instanceof Error ? e.message : 'Action impossible.') }
    finally { setBusy(false) }
  }

  function connect(provider: EmailProviderId, reconnect?: string) {
    // The provider's consent page replaces ORBIT; it comes back to the callback.
    void run(async () => { window.location.assign((await startEmailOAuth(provider, reconnect)).url) })
  }

  function replace(account: EmailAccount) {
    setAccounts((list) => list.map((a) => (a.id === account.id ? account : a)))
  }

  function disconnect(account: EmailAccount) {
    if (!window.confirm(`Déconnecter ${account.email_address} ? Les jetons d’accès enregistrés par ORBIT seront supprimés.`)) return
    void run(() => disconnectEmailAccount(account.id), (r) => {
      setAccounts(r.accounts)
      setNotice(r.revocation === 'revoked'
        ? 'Compte déconnecté : l’autorisation a été révoquée chez le fournisseur et les jetons supprimés.'
        : `Compte déconnecté et jetons supprimés. Retirez aussi l’accès d’ORBIT chez le fournisseur${r.manual_revoke_url ? ` : ${r.manual_revoke_url}` : '.'}`)
    })
  }

  function search(next?: string | null) {
    if (!selected) return
    void run(async () => {
      const result = await searchEmailAccount(selected, {
        text: filters.text || undefined, from: filters.from || undefined, since: filters.since || undefined,
        unread_only: filters.unread_only, cursor: next ?? undefined,
      })
      setHits(next ? [...hits, ...result.items] : result.items)
      setCursor(result.next_cursor)
      if (!next) setReader(null)
    })
  }

  const usable = accounts.filter((a) => a.is_enabled && a.read_permission_granted)
  const configurable = providers.filter((p) => p.enabled)
  const mismatch = configurable.map((p) => originMismatch(p.setup?.redirect_uri, window.location.origin)).find(Boolean)
  const providerOf = (id: string) => providers.find((p) => p.provider === id)

  return (
    <section className="card email-hub" aria-labelledby="email-hub-title">
      <header className="email-hub-header">
        <div>
          <h2 id="email-hub-title">Comptes email personnels</h2>
          <p>Connectez votre propre boîte Gmail ou Outlook. L’autorisation est donnée chez Google ou Microsoft :
            ORBIT ne demande jamais votre mot de passe et accède en <strong>lecture seule</strong> — il ne peut ni envoyer,
            ni modifier, ni supprimer un email. Vos comptes ne sont visibles que par vous.</p>
        </div>
        <button className="btn" disabled={busy} onClick={() => void run(reload)}>Actualiser</button>
      </header>
      {error && <div className="error-banner" role="alert">{error}</div>}
      {notice && <div className="success-banner" role="status">{notice}</div>}
      {mismatch && <p className="email-hub-warning" role="note">
        Ouvrez ORBIT à l’adresse <strong>{mismatch}</strong> pour connecter un compte : le fournisseur renvoie l’autorisation
        vers cette adresse, et la connexion ne peut être terminée que depuis le même navigateur et la même adresse.</p>}

      <div className="email-provider-grid">
        {!loaded && <p className="muted">Chargement…</p>}
        {providers.map((p) => {
          const count = accounts.filter((a) => a.provider === p.provider).length
          const card = providerCard(p, count)
          return (
            <article className={`email-provider-card tone-${card.tone}`} key={p.provider}>
              <header>
                <span className={`email-provider-mark mark-${p.provider}`} aria-hidden>{MARK[p.provider] ?? '✉'}</span>
                <div>
                  <h3>{PROVIDER_TITLE[p.provider] ?? p.label}</h3>
                  <span className={`email-pill tone-${card.tone}`}>{card.label}</span>
                </div>
              </header>
              <p className="email-provider-scope">{p.permission}</p>
              <button className="btn btn-primary" disabled={busy || !card.canConnect}
                aria-describedby={card.reason ? `reason-${p.provider}` : undefined}
                onClick={() => connect(p.provider)}>{card.action}</button>
              {card.reason && <p className="email-provider-reason" id={`reason-${p.provider}`}>{card.reason}</p>}
            </article>
          )
        })}
      </div>

      <div className="email-account-section">
        <h3>Vos comptes connectés</h3>
        {accounts.length === 0
          ? <p className="muted">Aucun compte connecté pour l’instant.</p>
          : <ul className="email-account-list">
            {accounts.map((a) => {
              const badge = accountBadge(a)
              const configured = providerOf(a.provider)?.configured ?? false
              return (
                <li className="email-account-row" key={a.id}>
                  <div className="email-account-main">
                    <div className="email-account-title">
                      <strong>{a.email_address}</strong>
                      <span className={`email-pill tone-${badge.tone}`}>{badge.label}</span>
                      {a.is_primary && <span className="email-pill tone-ready">Principal</span>}
                    </div>
                    <small>{PROVIDER_TITLE[a.provider] ?? a.provider_label}{a.display_name ? ` · ${a.display_name}` : ''}
                      {a.account_kind === 'work_school' ? ' · compte professionnel' : a.account_kind === 'personal' ? ' · compte personnel' : ''}</small>
                    <small>Autorisation : {a.permission} · {TOKEN_STATE_LABEL[a.token_state] ?? a.token_state}</small>
                    <small>Dernière vérification : {a.last_checked_at ? formatEmailDate(a.last_checked_at) : 'jamais'}</small>
                    {a.error && <small className="connector-error">{a.error.category} : {a.error.message}</small>}
                  </div>
                  <div className="email-account-actions">
                    <button className="btn" disabled={busy} onClick={() => void run(() => testEmailAccount(a.id), (r) => replace(r.account))}>Tester</button>
                    <button className="btn" disabled={busy} onClick={() => void run(() => refreshEmailAccountStatus(a.id), (r) => replace(r.account))}>Actualiser le statut</button>
                    {badge.reconnect && <button className="btn btn-primary" disabled={busy || !configured} onClick={() => connect(a.provider, a.id)}>Reconnecter</button>}
                    {!a.is_primary && accounts.length > 1 && <button className="btn" disabled={busy} onClick={() => void run(() => updateEmailAccount(a.id, { is_primary: true }), (r) => setAccounts(r.accounts))}>Définir principal</button>}
                    <button className="btn" disabled={busy} onClick={() => void run(() => updateEmailAccount(a.id, { is_enabled: !a.is_enabled }), (r) => setAccounts(r.accounts))}>{a.is_enabled ? 'Désactiver' : 'Activer'}</button>
                    <button className="btn btn-danger-outline" disabled={busy} onClick={() => disconnect(a)}>Déconnecter</button>
                  </div>
                </li>
              )
            })}
          </ul>}
        {usable.length > 0 && <p className="email-hub-tip">Dans le chat, demandez par exemple « Résume mes cinq derniers emails »
          ou « Quels emails demandent une action de ma part ? ». Sans précision, le compte principal est utilisé.</p>}
      </div>

      {usable.length > 0 && <details className="email-details">
        <summary>Rechercher dans mes emails</summary>
        <form className="connector-search-form" onSubmit={(e) => { e.preventDefault(); search() }}>
          <select className="input" aria-label="Compte email" value={selected} onChange={(e) => { setSelected(e.target.value); setHits([]); setReader(null) }}>
            {usable.map((a) => <option key={a.id} value={a.id}>{PROVIDER_LABEL[a.provider]} · {a.email_address}</option>)}
          </select>
          <input className="input" placeholder="Mots-clés" maxLength={200} value={filters.text} onChange={(e) => setFilters({ ...filters, text: e.target.value })} />
          <input className="input" placeholder="Expéditeur" maxLength={254} value={filters.from} onChange={(e) => setFilters({ ...filters, from: e.target.value })} />
          <input className="input" type="date" aria-label="Depuis le" value={filters.since} onChange={(e) => setFilters({ ...filters, since: e.target.value })} />
          <label className="connector-toggle-inline"><input type="checkbox" checked={filters.unread_only} onChange={(e) => setFilters({ ...filters, unread_only: e.target.checked })} /> Non lus</label>
          <button className="btn btn-primary" disabled={busy}>Rechercher</button>
        </form>
        {hits.length > 0 && <div className="connector-mail-list">{hits.map((hit) => (
          <button className="connector-mail-row" key={hit.ref} disabled={busy} onClick={() => void run(() => readEmailMessage(selected, hit.ref), (r) => setReader(r.message))}>
            <strong>{hit.subject || '(sans objet)'}{hit.is_unread ? ' · non lu' : ''}</strong>
            <span>{senderLabel(hit.sender)} · {formatEmailDate(hit.received_at)}</span>
            {hit.snippet && <span>{hit.snippet}</span>}
          </button>
        ))}</div>}
        {cursor && <button className="btn" disabled={busy} onClick={() => search(cursor)}>Plus de résultats</button>}
        {reader && <article className="connector-mail-reader">
          <h3>{reader.subject || '(sans objet)'}</h3>
          <p>{senderLabel(reader.sender)} · {formatEmailDate(reader.received_at)}
            {safeExternalLink(reader.web_link) && <> · <a href={safeExternalLink(reader.web_link)!} target="_blank" rel="noopener noreferrer">Ouvrir l’original</a></>}</p>
          {reader.attachments.length > 0 && <p>Pièces jointes (non téléchargées) : {reader.attachments.map((f) => `${f.filename ?? 'sans nom'}${f.size_bytes != null ? ` (${formatBytes(f.size_bytes)})` : ''}`).join(', ')}</p>}
          <pre>{reader.body_text || '(aucun corps lisible)'}</pre>
          {reader.body_truncated && <small className="muted">Contenu tronqué : ouvrez l’original pour le lire en entier.</small>}
        </article>}
        <p className="muted">Lecture à la demande : le contenu n’est ni indexé ni conservé, les pièces jointes ne sont pas téléchargées.</p>
      </details>}

      <details className="email-details email-help" id="email-help">
        <summary>Comment activer la connexion email ?</summary>
        <p>Cette configuration est faite une seule fois par l’administrateur du serveur ORBIT. Ensuite, chaque utilisateur
          connecte lui-même son compte avec le bouton de son fournisseur. Les secrets restent dans le fichier <code>.env</code>
          du serveur : jamais dans le navigateur, les captures ou GitHub.</p>
        {providers.filter((p) => p.provider !== 'yahoo').map((p) => <SetupSteps key={p.provider} provider={p} />)}
        <section className="email-setup">
          <h4>Yahoo Mail</h4>
          <p>Non disponible : Yahoo réserve l’accès en lecture aux applications qu’il a approuvées (scope <code>mail-r</code>).
            La connexion sera activée après cette approbation ; aucun mot de passe d’application n’est utilisé.</p>
        </section>
      </details>
    </section>
  )
}

function SettingsChecklist({ settings }: { settings: { name: string; ok: boolean }[] }) {
  return (
    <ul className="email-setup-checklist" aria-label="Variables requises">
      {settings.map((s) => (
        <li key={s.name} className={s.ok ? 'ok' : 'missing'}>
          <span aria-hidden>{s.ok ? '✓' : '✗'}</span> <code>{s.name}</code> {s.ok ? 'valide' : 'à renseigner ou à corriger'}
        </li>
      ))}
    </ul>
  )
}

function SetupSteps({ provider }: { provider: EmailProviderStatus }) {
  const redirect = provider.setup?.redirect_uri ?? ''
  const restart = 'docker compose up -d --no-deps backend'
  if (provider.provider === 'gmail') {
    return (
      <section className="email-setup">
        <h4>Gmail / Google Workspace {provider.configured ? '— activé' : '— à configurer'}</h4>
        <ol>
          <li>Dans <strong>Google Cloud Console</strong>, choisissez ou créez un projet, puis activez <strong>Gmail API</strong> (API et services → Bibliothèque).</li>
          <li>Configurez l’<strong>écran de consentement OAuth</strong> (nom, e-mail d’assistance) et ajoutez uniquement l’autorisation
            de lecture <code>https://www.googleapis.com/auth/gmail.readonly</code>. En mode « Test », ajoutez les adresses Gmail
            autorisées comme utilisateurs test (dans ce mode, Google fait expirer l’autorisation au bout de 7 jours).</li>
          <li>Identifiants → <strong>Créer un ID client OAuth</strong>, type <strong>Application Web</strong>, avec cette URI de
            redirection autorisée, à l’identique : <code className="email-setup-uri">{redirect}</code></li>
          <li>Dans le fichier <code>.env</code> à la racine du projet ORBIT, renseignez <code>GMAIL_OAUTH_CLIENT_ID</code> (se termine
            par <code>.apps.googleusercontent.com</code>) et <code>GMAIL_OAUTH_CLIENT_SECRET</code>.</li>
          <li>Rechargez le backend : <code>{restart}</code>, puis actualisez cette page (Ctrl + F5).</li>
        </ol>
        <SettingsChecklist settings={provider.setup?.settings ?? []} />
      </section>
    )
  }
  return (
    <section className="email-setup">
      <h4>Outlook / Hotmail / Microsoft 365 {provider.configured ? '— activé' : '— à configurer'}</h4>
      <ol>
        <li>Dans le portail <strong>Microsoft Entra</strong>, ouvrez « Inscriptions d’applications » → <strong>Nouvelle inscription</strong>.</li>
        <li>Types de comptes : « comptes dans un annuaire organisationnel et comptes Microsoft personnels » (autorité configurée :
          <code>{provider.setup?.authority ?? 'common'}</code>). Autorisations d’API → Microsoft Graph → <strong>autorisations déléguées</strong> :
          <code>Mail.Read</code>, <code>offline_access</code>, <code>openid</code>, <code>email</code>, <code>profile</code> — aucune autorisation
          d’écriture ou d’envoi. Si votre organisation l’exige, un administrateur Microsoft doit approuver l’application.</li>
        <li>Authentification → Ajouter une plateforme <strong>Web</strong> avec cette URI de redirection, à l’identique :
          <code className="email-setup-uri">{redirect}</code></li>
        <li>Certificats et secrets → <strong>Nouveau secret client</strong>. Dans <code>.env</code>, renseignez
          <code>OUTLOOK_OAUTH_CLIENT_ID</code> (l’« ID d’application (client) ») et <code>OUTLOOK_OAUTH_CLIENT_SECRET</code>
          (la <em>Valeur</em> du secret, pas son identifiant).</li>
        <li>Rechargez le backend : <code>{restart}</code>, puis actualisez cette page (Ctrl + F5).</li>
      </ol>
      <SettingsChecklist settings={provider.setup?.settings ?? []} />
    </section>
  )
}
