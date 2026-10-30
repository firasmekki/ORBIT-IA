import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import {
  addIMAPAccount, disconnectEmailAccount, emailAccounts, readEmailMessage, readIMAPMessage, refreshEmailAccountStatus, searchEmailAccount, searchIMAPAccount, setEmailSharingConsent,
  startEmailOAuth, testEmailAccount, updateEmailAccount,
  type EmailAccount, type EmailListItem, type EmailProviderId, type EmailProviderStatus,
} from '../api/endpoints'
import { useAuth } from '../context/AuthContext'
import { Disclosure } from './Disclosure'
import { IconMail } from './Icons'
import {
  PROVIDER_DESCRIPTION, PROVIDER_LABEL, PROVIDER_SCOPE, PROVIDER_TITLE, accountBadge, connectableProviders, formatBytes, formatEmailDate,
  oauthOutcomeMessage, originMismatch, providerCard, safeExternalLink, senderLabel,
} from '../lib/emailAccounts'

type Reader = Awaited<ReturnType<typeof readEmailMessage>>['message']

const MARK: Record<string, string> = { gmail: 'G', outlook: 'O', yahoo: 'Y', imap: 'I' }
const EMPTY_IMAP = { email_address: '', label: '', host: '', port: 993, tls_mode: 'implicit_tls', username: '', password: '' }

/** "Mes comptes email": the user's read-only mailboxes (Gmail, Outlook, IMAP)
 * and one action to connect another. Server OAuth setup lives in
 * Administration (EmailIntegrationsPanel), never on this page. */
export function EmailAccountsPanel() {
  const { user } = useAuth()
  const [accounts, setAccounts] = useState<EmailAccount[]>([])
  const [providers, setProviders] = useState<EmailProviderStatus[]>([])
  const [loaded, setLoaded] = useState(false)
  const [busy, setBusy] = useState(false)
  const [dialog, setDialog] = useState<'providers' | 'imap' | null>(null)
  const [imapForm, setImapForm] = useState(EMPTY_IMAP)
  // ?email_oauth=<code>&provider=<p>: where the provider's redirect lands (a code, never a provider message)
  const [returned] = useState(() => {
    const params = new URLSearchParams(window.location.search)
    const provider = params.get('provider')
    return oauthOutcomeMessage(params.get('email_oauth'), provider ? PROVIDER_LABEL[provider] : undefined)
  })
  const [error, setError] = useState<string | null>(returned && !returned.ok ? returned.text : null)
  const [notice, setNotice] = useState<string | null>(returned?.ok ? returned.text : null)

  async function reload() {
    const result = await emailAccounts()
    setAccounts(result.accounts)
    setProviders(result.providers)
    setLoaded(true)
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

  function saveImap(event: FormEvent) {
    event.preventDefault()
    void run(() => addIMAPAccount(imapForm), (result) => {
      setAccounts(result.accounts)
      setImapForm(EMPTY_IMAP)
      setDialog(null)
      setNotice('Compte IMAP vérifié et connecté en lecture seule.')
    })
  }

  const usable = accounts.filter((a) => a.is_enabled && a.read_permission_granted)
  const mismatch = providers.filter((p) => p.enabled && p.provider !== 'imap')
    .map((p) => originMismatch(p.setup?.redirect_uri, window.location.origin)).find(Boolean)
  const providerOf = (id: string) => providers.find((p) => p.provider === id)
  const openPicker = () => { setError(null); setDialog('providers') }

  return (
    <section className="card email-hub" aria-labelledby="email-hub-title">
      <header className="email-hub-header">
        <div>
          <h2 id="email-hub-title">Mes comptes email</h2>
          <p>Gérez vos boîtes email connectées à ORBIT. Les accès sont strictement en lecture seule :
            ORBIT ne peut ni envoyer, ni modifier, ni supprimer vos emails.</p>
        </div>
        <div className="email-hub-header-actions">
          <button className="btn" type="button" disabled={busy} onClick={() => void run(reload)}>Actualiser</button>
          {loaded && accounts.length > 0 && <button className="btn btn-primary" type="button" disabled={busy}
            onClick={openPicker}>+ Connecter un compte email</button>}
        </div>
      </header>
      {error && <div className="error-banner" role="alert">{error}</div>}
      {notice && <div className="success-banner" role="status">{notice}</div>}
      {mismatch && <p className="email-hub-warning" role="note">
        Ouvrez ORBIT à l’adresse <strong>{mismatch}</strong> pour connecter un compte Gmail ou Outlook : l’autorisation
        revient vers cette adresse et doit être terminée dans le même navigateur.</p>}

      {!loaded && !error && <p className="muted" role="status">Chargement des comptes…</p>}
      {loaded && accounts.length === 0 && <div className="email-empty">
        <span className="email-empty-icon" aria-hidden="true"><IconMail size={22} /></span>
        <div className="email-empty-text">
          <strong>Aucun compte email connecté</strong>
          <p>Connectez votre boîte Gmail, Outlook ou IMAP pour permettre à ORBIT de rechercher et résumer vos emails en lecture seule.</p>
        </div>
        <button className="btn btn-primary email-empty-action" type="button" disabled={busy} onClick={openPicker}>
          + Connecter un compte email</button>
      </div>}
      {loaded && accounts.length > 0 && <div className="email-account-table-wrap">
        <table className="email-account-table">
          <caption className="sr-only">Comptes email connectés</caption>
          <thead><tr><th scope="col">Fournisseur</th><th scope="col">Compte</th><th scope="col">Statut</th>
            <th scope="col">Permission</th><th scope="col">Dernière vérification</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
          <tbody>
            {accounts.map((a) => {
              const badge = accountBadge(a)
              const owned = a.ownership !== 'shared'
              const configured = providerOf(a.provider)?.configured ?? false
              return (
                <tr key={a.id}>
                  <td data-label="Fournisseur"><span className="email-provider-name">
                    <span className={`email-provider-mark mark-${a.provider}`} aria-hidden="true">{MARK[a.provider] ?? '✉'}</span>
                    {PROVIDER_LABEL[a.provider] ?? a.provider_label}</span></td>
                  <td data-label="Compte"><div className="email-account-identity">
                    <strong>{a.email_address}</strong>
                    <span className="email-account-meta">
                      {a.label || a.display_name ? <span>{a.label || a.display_name}</span> : null}
                      {a.is_primary && <span className="email-pill tone-neutral">Principal</span>}
                      {!owned && <span>Partagé par {a.owner_name ?? 'un collègue'}</span>}
                    </span>
                  </div></td>
                  <td data-label="Statut">
                    <span className={`email-pill tone-${badge.tone}`}>{badge.label}</span>
                    {a.error && <small className="email-account-error">{a.error.message}</small>}
                  </td>
                  <td data-label="Permission"><span className="email-account-permission">{a.permission || 'Lecture seule'}</span></td>
                  <td data-label="Dernière vérification">{a.last_checked_at ? formatEmailDate(a.last_checked_at) : 'Jamais'}</td>
                  <td data-label="Actions">
                    {owned ? <div className="email-account-actions" role="group" aria-label={`Actions pour ${a.email_address}`}>
                      {badge.reconnect
                        ? <button className="btn btn-primary btn-sm" type="button" disabled={busy || !configured} onClick={() => connect(a.provider, a.id)}>Reconnecter</button>
                        : <button className="btn btn-sm" type="button" disabled={busy} onClick={() => void run(() => testEmailAccount(a.id), (r) => replace(r.account))}>Tester</button>}
                      <AccountMenu label={`Plus d’actions pour ${a.email_address}`} disabled={busy} items={[
                        { label: 'Actualiser le statut', onSelect: () => void run(() => refreshEmailAccountStatus(a.id), (r) => replace(r.account)) },
                        ...(badge.reconnect ? [{ label: 'Tester', onSelect: () => void run(() => testEmailAccount(a.id), (r) => replace(r.account)) }] : []),
                        ...(!a.is_primary && accounts.length > 1 ? [{ label: 'Définir comme principal', onSelect: () => void run(() => updateEmailAccount(a.id, { is_primary: true }), (r) => setAccounts(r.accounts)) }] : []),
                        { label: a.owner_consent ? 'Retirer le consentement de partage' : 'Autoriser le partage', onSelect: () => void run(async () => { const x = await setEmailSharingConsent(a.id, !a.owner_consent); await reload(); return x }, (x) => setNotice(x.owner_consent ? 'Consentement de partage enregistré.' : 'Consentement de partage retiré.')) },
                        { label: a.is_enabled ? 'Désactiver' : 'Activer', onSelect: () => void run(() => updateEmailAccount(a.id, { is_enabled: !a.is_enabled }), (r) => setAccounts(r.accounts)) },
                        { label: 'Déconnecter', danger: true, onSelect: () => disconnect(a) },
                      ]} />
                    </div> : <span className="muted email-account-shared">Accès partagé</span>}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>}
      {usable.length > 0 && <p className="email-hub-tip">Dans le chat : « Résume mes cinq derniers emails » ou
        « Quels emails demandent une action de ma part ? ». Sans précision, le compte principal est utilisé.</p>}

      {usable.length > 0 && <Disclosure variant="inline" headingLevel={3} title="Rechercher dans mes emails"
        summary="Recherche ponctuelle, sans conservation du contenu.">
        <MailboxSearch accounts={usable} busy={busy} run={run} />
      </Disclosure>}

      {dialog && <ConnectDialog view={dialog} busy={busy} providers={providers} accounts={accounts}
        isDirector={user?.role === 'DIRECTOR'} imapForm={imapForm} setImapForm={setImapForm}
        onConnect={connect} onImap={() => setDialog('imap')} onBack={() => setDialog('providers')}
        onSubmitImap={saveImap} onClose={() => setDialog(null)} />}
    </section>
  )
}

function ConnectDialog({ view, busy, providers, accounts, isDirector, imapForm, setImapForm, onConnect, onImap, onBack, onSubmitImap, onClose }: {
  view: 'providers' | 'imap'
  busy: boolean
  providers: EmailProviderStatus[]
  accounts: EmailAccount[]
  isDirector: boolean
  imapForm: typeof EMPTY_IMAP
  setImapForm: (value: typeof EMPTY_IMAP) => void
  onConnect: (provider: EmailProviderId) => void
  onImap: () => void
  onBack: () => void
  onSubmitImap: (event: FormEvent) => void
  onClose: () => void
}) {
  const dialogRef = useRef<HTMLElement>(null)
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null
    return () => opener?.focus?.()
  }, [])
  useEffect(() => {
    dialogRef.current?.querySelector<HTMLElement>('input, button:not(:disabled)')?.focus()
  }, [view])
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const options = connectableProviders(providers)
  const anyUnconfigured = options.some((p) => !p.configured)
  return (
    <div className="email-dialog-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose() }}>
      <section ref={dialogRef} className="card email-dialog" role="dialog" aria-modal="true"
        aria-labelledby={view === 'imap' ? 'imap-dialog-title' : 'connect-dialog-title'}>
        {view === 'providers' ? <>
          <header className="email-dialog-header">
            <div>
              <h3 id="connect-dialog-title">Connecter un compte email</h3>
              <p>Choisissez votre fournisseur. ORBIT demande uniquement un accès en lecture seule.</p>
            </div>
            <button type="button" className="btn btn-sm" onClick={onClose}>Fermer</button>
          </header>
          <ul className="email-provider-options">
            {options.map((p) => {
              const imap = p.provider === 'imap'
              const card = providerCard(p, accounts.filter((a) => a.provider === p.provider).length)
              const reasonId = `email-provider-reason-${p.provider}`
              const reason = card.canConnect ? null
                : imap ? 'Clé de chiffrement des comptes email à configurer par l’administrateur.' : card.reason
              return (
                <li key={p.provider}>
                  <button type="button" className="email-provider-option" disabled={busy || !card.canConnect}
                    aria-describedby={reason ? reasonId : undefined}
                    onClick={() => (imap ? onImap() : onConnect(p.provider))}>
                    <span className={`email-provider-mark mark-${p.provider}`} aria-hidden="true">{MARK[p.provider] ?? '✉'}</span>
                    <span className="email-provider-option-text">
                      <strong>{PROVIDER_TITLE[p.provider] ?? p.label}</strong>
                      <span>{PROVIDER_DESCRIPTION[p.provider]}</span>
                      <span className="email-provider-option-scope">{imap ? 'Lecture seule · TLS vérifié' : <>Lecture seule · <code>{PROVIDER_SCOPE[p.provider]}</code></>}</span>
                      {reason && <span className="email-provider-reason" id={reasonId}>{reason}</span>}
                    </span>
                    <span className="email-provider-option-side">
                      <span className={`email-pill tone-${card.canConnect ? 'ok' : 'warn'}`}>{card.canConnect ? 'Disponible' : 'Configuration administrateur requise'}</span>
                      {card.canConnect && <span className="email-provider-option-go">{imap ? 'Configurer' : 'Connecter'} <span aria-hidden="true">›</span></span>}
                    </span>
                  </button>
                </li>
              )
            })}
          </ul>
          {anyUnconfigured && (isDirector
            ? <p className="email-dialog-note">Configurez les fournisseurs dans <Link to="/settings#integrations" onClick={onClose}>Paramètres → Intégrations</Link>.</p>
            : <p className="email-dialog-note">Un fournisseur indisponible doit d’abord être configuré par l’administrateur d’ORBIT.</p>)}
        </> : <>
          <header className="email-dialog-header">
            <div><h3 id="imap-dialog-title">Ajouter un compte IMAP</h3><p>Les identifiants seront testés puis chiffrés sur le serveur. ORBIT n’effectue aucune écriture dans la boîte.</p></div>
            <button type="button" className="btn btn-sm" onClick={onClose}>Fermer</button>
          </header>
          <form className="email-imap-form" onSubmit={onSubmitImap}>
            <label>Adresse email<input className="input" type="email" required autoComplete="email" value={imapForm.email_address} onChange={(e) => setImapForm({ ...imapForm, email_address: e.target.value })} /></label>
            <label>Nom du compte (facultatif)<input className="input" maxLength={80} value={imapForm.label} onChange={(e) => setImapForm({ ...imapForm, label: e.target.value })} /></label>
            <label>Serveur IMAP<input className="input" required autoComplete="off" placeholder="imap.exemple.com" value={imapForm.host} onChange={(e) => setImapForm({ ...imapForm, host: e.target.value })} /></label>
            <div className="email-imap-fields">
              <label>Port<select className="input" value={imapForm.port} onChange={(e) => setImapForm({ ...imapForm, port: Number(e.target.value), tls_mode: e.target.value === '993' ? 'implicit_tls' : 'starttls' })}><option value={993}>993</option><option value={143}>143 (STARTTLS)</option></select></label>
              <label>Mode TLS<select className="input" value={imapForm.tls_mode} onChange={(e) => setImapForm({ ...imapForm, tls_mode: e.target.value, port: e.target.value === 'implicit_tls' ? 993 : 143 })}><option value="implicit_tls">TLS implicite</option><option value="starttls">STARTTLS obligatoire</option></select></label>
            </div>
            <label>Identifiant IMAP<input className="input" required autoComplete="username" value={imapForm.username} onChange={(e) => setImapForm({ ...imapForm, username: e.target.value })} /></label>
            <label>Mot de passe ou mot de passe d’application<input className="input" type="password" required autoComplete="new-password" value={imapForm.password} onChange={(e) => setImapForm({ ...imapForm, password: e.target.value })} /></label>
            <footer><button type="button" className="btn" onClick={onBack}>Retour</button><button type="submit" className="btn btn-primary" disabled={busy}>{busy ? 'Test de connexion…' : 'Tester et enregistrer'}</button></footer>
          </form>
        </>}
      </section>
    </div>
  )
}

/** Secondary account actions behind one "⋯" button (keyboard: Escape closes). */
function AccountMenu({ label, disabled, items }: {
  label: string
  disabled: boolean
  items: { label: string; danger?: boolean; onSelect: () => void }[]
}) {
  const [open, setOpen] = useState(false)
  const rootRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const onDown = (event: MouseEvent) => { if (!rootRef.current?.contains(event.target as Node)) setOpen(false) }
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    rootRef.current?.querySelector<HTMLElement>('[role="menuitem"]')?.focus()
    return () => { document.removeEventListener('mousedown', onDown); document.removeEventListener('keydown', onKey) }
  }, [open])
  return (
    <div className="email-account-menu" ref={rootRef}>
      <button type="button" className="btn btn-sm email-account-menu-toggle" aria-haspopup="menu" aria-expanded={open}
        aria-label={label} title="Plus d’actions" disabled={disabled} onClick={() => setOpen((v) => !v)}>⋯</button>
      {open && <ul className="email-account-menu-list" role="menu" aria-label={label}>
        {items.map((item) => <li key={item.label} role="none">
          <button type="button" role="menuitem" className={item.danger ? 'is-danger' : undefined}
            onClick={() => { setOpen(false); item.onSelect() }}>{item.label}</button>
        </li>)}
      </ul>}
    </div>
  )
}

function MailboxSearch({ accounts, busy, run }: {
  accounts: EmailAccount[]
  busy: boolean
  run: <T>(action: () => Promise<T>, after?: (value: T) => void) => Promise<void>
}) {
  const [selected, setSelected] = useState(accounts.find((a) => a.is_primary)?.id ?? accounts[0]?.id ?? '')
  const [filters, setFilters] = useState({ text: '', from: '', since: '', unread_only: false })
  const [hits, setHits] = useState<EmailListItem[]>([])
  const [cursor, setCursor] = useState<string | null>(null)
  const [reader, setReader] = useState<Reader | null>(null)
  const [searched, setSearched] = useState(false)

  function search(next?: string | null) {
    if (!selected) return
    void run(async () => {
      if (!next) { setHits([]); setReader(null); setSearched(false) }
      const account = accounts.find((a) => a.id === selected)
      if (account?.provider === 'imap') {
        const result = await searchIMAPAccount(selected, { text: filters.text || undefined, sender: filters.from || undefined })
        const items: EmailListItem[] = result.messages.map((m) => ({ ref: m.uid, thread_ref: null,
          sender: m.from ? { address: m.from, name: null } : null, subject: m.subject, received_at: m.date || null,
          snippet: null, is_unread: null, has_attachments: null, web_link: null }))
        setHits(items); setCursor(null)
      } else {
        const result = await searchEmailAccount(selected, {
          text: filters.text || undefined, from: filters.from || undefined, since: filters.since || undefined,
          unread_only: filters.unread_only, cursor: next ?? undefined,
        })
        setHits(next ? [...hits, ...result.items] : result.items)
        setCursor(result.next_cursor)
      }
      if (!next) setReader(null)
      setSearched(true)
    })
  }

  return (
    <>
      <form className="email-search-form" onSubmit={(e) => { e.preventDefault(); search() }}>
        <label>Compte<select className="input" value={selected} onChange={(e) => { setSelected(e.target.value); setHits([]); setReader(null); setSearched(false) }}>
          {accounts.map((a) => <option key={a.id} value={a.id}>{PROVIDER_LABEL[a.provider] ?? 'IMAP'} · {a.email_address}</option>)}
        </select></label>
        <label>Mots-clés<input className="input" maxLength={200} value={filters.text} onChange={(e) => setFilters({ ...filters, text: e.target.value })} /></label>
        <label>Expéditeur<input className="input" maxLength={254} value={filters.from} onChange={(e) => setFilters({ ...filters, from: e.target.value })} /></label>
        <label>Depuis le<input className="input" type="date" value={filters.since} onChange={(e) => setFilters({ ...filters, since: e.target.value })} /></label>
        <label className="connector-toggle-inline"><input type="checkbox" checked={filters.unread_only} onChange={(e) => setFilters({ ...filters, unread_only: e.target.checked })} /> Non lus uniquement</label>
        <button className="btn btn-primary" type="submit" disabled={busy}>Rechercher</button>
      </form>
      {searched && hits.length === 0 && <p className="email-search-empty" role="status">Aucun email ne correspond à ces critères pour ce compte.</p>}
      {hits.length > 0 && <div className="connector-mail-list">{hits.map((hit) => (
        <button type="button" className="connector-mail-row" key={hit.ref} disabled={busy} onClick={() => {
          const account = accounts.find((a) => a.id === selected)
          if (account?.provider === 'imap') void run(() => readIMAPMessage(selected, hit.ref), (r) => setReader({
            ...hit, body_text: r.message.body, body_truncated: false, attachments: [],
          }))
          else void run(() => readEmailMessage(selected, hit.ref), (r) => setReader(r.message))
        }}>
          <strong>{hit.subject || '(sans objet)'}{hit.is_unread ? ' · non lu' : ''}</strong>
          <span>{senderLabel(hit.sender)} · {formatEmailDate(hit.received_at)}</span>
          {hit.snippet && <span>{hit.snippet}</span>}
        </button>
      ))}</div>}
      {cursor && <button type="button" className="btn" disabled={busy} onClick={() => search(cursor)}>Plus de résultats</button>}
      {reader && <article className="connector-mail-reader">
        <h4>{reader.subject || '(sans objet)'}</h4>
        <p>{senderLabel(reader.sender)} · {formatEmailDate(reader.received_at)}
          {safeExternalLink(reader.web_link) && <> · <a href={safeExternalLink(reader.web_link)!} target="_blank" rel="noopener noreferrer">Ouvrir l’original</a></>}</p>
        {reader.attachments.length > 0 && <p>Pièces jointes (non téléchargées) : {reader.attachments.map((f) => `${f.filename ?? 'sans nom'}${f.size_bytes != null ? ` (${formatBytes(f.size_bytes)})` : ''}`).join(', ')}</p>}
        <pre>{reader.body_text || '(aucun corps lisible)'}</pre>
        {reader.body_truncated && <small className="muted">Contenu tronqué : ouvrez l’original pour le lire en entier.</small>}
      </article>}
    </>
  )
}
