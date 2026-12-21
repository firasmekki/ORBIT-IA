import { useEffect, useState } from 'react'
import { adminEmailAccounts, emailAccounts, type EmailProviderStatus } from '../api/endpoints'
import { Disclosure } from './Disclosure'
import { integrationGroups, type IntegrationCheck } from '../lib/emailAccounts'

const TONE = { ok: 'ok', missing: 'warn', unavailable: 'off', unknown: 'off', info: 'neutral' } as const

function CheckList({ checks, label }: { checks: IntegrationCheck[]; label: string }) {
  return (
    <ul className="email-integration-list" aria-label={label}>
      {checks.map((check) => <li key={check.label}>
        <span className="email-integration-text">
          <strong>{check.label}</strong>
          {check.value !== undefined && <code className="email-integration-value">{check.value || 'Non définie'}</code>}
        </span>
        <span className={`email-pill tone-${TONE[check.state]}`}>{check.detail}</span>
      </li>)}
    </ul>
  )
}

/** Paramètres → Intégrations (Director only; the page mounts it only for that
 * role). Server-side setup of the read-only mailbox providers: each required
 * variable's validity, never a value - the secrets stay in the server's .env.
 * Users only see "Mes comptes email" on Connectivité. */
export function EmailIntegrationsPanel() {
  const [providers, setProviders] = useState<EmailProviderStatus[] | null>(null)
  const [imapAccounts, setImapAccounts] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    emailAccounts().then((r) => setProviders(r.providers))
      .catch((e) => setError(e instanceof Error ? e.message : 'État des intégrations email indisponible.'))
    // Director-only account list; absent from an older backend: the count is
    // then reported as not communicated, never guessed.
    adminEmailAccounts().then((r) => setImapAccounts(r.accounts.filter((a) => a.provider === 'imap').length))
      .catch(() => setImapAccounts(null))
  }, [])

  const groups = providers ? integrationGroups(providers, imapAccounts) : null
  return (
    <section className="email-integrations" aria-labelledby="email-integrations-title">
      <div className="email-integrations-head">
        <h2 id="email-integrations-title">Intégrations email</h2>
        <p className="muted">Configuration serveur des connexions email en lecture seule. Les secrets restent dans le
          fichier <code>.env</code> du serveur : seul leur état est affiché ici, jamais leur valeur. Un fournisseur
          configuré n’est pas un compte connecté : les comptes sont connectés par chaque utilisateur dans Connectivité.</p>
      </div>
      {error && <div className="error-banner" role="alert">{error}</div>}
      {!providers && !error && <p className="muted" role="status">Chargement…</p>}
      {groups && <div className="email-integration-blocks">
        <section className="card card-pad email-integration-block" aria-labelledby="int-auth">
          <h3 id="int-auth">Authentification email</h3>
          <CheckList checks={groups.auth} label="Authentification email" />
        </section>
        <section className="card card-pad email-integration-block" aria-labelledby="int-infra">
          <h3 id="int-infra">Infrastructure et sécurité</h3>
          <CheckList checks={groups.infra} label="Infrastructure et sécurité" />
        </section>
        <section className="card card-pad email-integration-block" aria-labelledby="int-redirect">
          <h3 id="int-redirect">URI de redirection</h3>
          <CheckList checks={groups.redirects} label="URI de redirection" />
        </section>
      </div>}
      {providers && <Disclosure className="email-help" title="Guide de configuration"
        summary={<p>Google Cloud, Microsoft Entra et IMAP individuel : variables requises et redémarrage du backend.</p>}>
        <p className="email-help-intro">Renseignez les secrets dans le fichier <code>.env</code> du serveur (jamais dans le
          navigateur, une capture d’écran ou GitHub). Après modification, rechargez le backend
          (<code>docker compose up -d --no-deps backend</code>) puis cette page.</p>
        <div className="email-help-guides">
          {providers.filter((p) => p.provider === 'gmail' || p.provider === 'outlook').map((p) => <SetupGuide key={p.provider} provider={p} />)}
        </div>
        <section className="email-setup"><h4>Autre compte IMAP · TLS obligatoire</h4><p>Nécessite la
          clé <code>EMAIL_TOKEN_ENCRYPTION_KEY</code>. Chaque utilisateur indique le serveur et les paramètres TLS fournis par son
          hébergeur. Le port 993 utilise TLS implicite ; le port 143 exige STARTTLS. Les destinations privées sont bloquées
          sauf si elles figurent dans <code>IMAP_INTERNAL_ALLOWED_HOSTS</code>.</p></section>
        <p className="email-help-yahoo"><strong>Yahoo Mail</strong> — indisponible tant que Yahoo n’a pas accordé l’accès
          développeur en lecture (<code>mail-r</code>) ; aucun mot de passe d’application n’est utilisé.</p>
      </Disclosure>}
    </section>
  )
}

function SetupChecklist({ settings }: { settings: { name: string; ok: boolean }[] }) {
  return (
    <ul className="email-setup-checklist" aria-label="État des variables requises">
      {settings.map((s) => (
        <li key={s.name} className={s.ok ? 'ok' : 'missing'}>
          <span aria-hidden="true">{s.ok ? '✓' : '✗'}</span> <code>{s.name}</code> <span>{s.ok ? 'valide' : 'à renseigner'}</span>
        </li>
      ))}
    </ul>
  )
}

function SetupGuide({ provider }: { provider: EmailProviderStatus }) {
  const redirect = provider.setup?.redirect_uri ?? ''
  const gmail = provider.provider === 'gmail'
  return (
    <section className="email-setup" aria-labelledby={`email-setup-${provider.provider}`}>
      <h4 id={`email-setup-${provider.provider}`}>
        {gmail ? 'Gmail · Google Cloud OAuth' : 'Outlook · Microsoft Entra ID'}
        <span className={`email-pill tone-${provider.configured ? 'ok' : 'warn'}`}>{provider.configured ? 'Configuré' : 'À configurer'}</span>
      </h4>
      {gmail ? (
        <ol>
          <li>Google Cloud Console : activez <strong>Gmail API</strong>.</li>
          <li>Écran de consentement : autorisation <code>gmail.readonly</code> seulement ; en mode Test, ajoutez les adresses
            autorisées (accès valable 7 jours dans ce mode).</li>
          <li>Créez un <strong>ID client OAuth « Application Web »</strong> avec l’URI de redirection :
            <code className="email-setup-uri">{redirect}</code></li>
          <li>Dans <code>.env</code> : <code>GMAIL_OAUTH_CLIENT_ID</code> (…<code>.apps.googleusercontent.com</code>) et{' '}
            <code>GMAIL_OAUTH_CLIENT_SECRET</code>.</li>
        </ol>
      ) : (
        <ol>
          <li>Microsoft Entra : <strong>Inscriptions d’applications → Nouvelle inscription</strong> (comptes professionnels et
            personnels ; autorité <code>{provider.setup?.authority ?? 'common'}</code>).</li>
          <li>Autorisations déléguées Microsoft Graph : <code>Mail.Read</code>, <code>offline_access</code>, <code>openid</code>,
            <code>email</code>, <code>profile</code>. Une organisation peut exiger l’approbation d’un administrateur.</li>
          <li>Authentification → plateforme <strong>Web</strong>, URI de redirection :
            <code className="email-setup-uri">{redirect}</code></li>
          <li>Dans <code>.env</code> : <code>OUTLOOK_OAUTH_CLIENT_ID</code> (ID d’application) et{' '}
            <code>OUTLOOK_OAUTH_CLIENT_SECRET</code> (la <em>valeur</em> du secret client).</li>
        </ol>
      )}
      <SetupChecklist settings={provider.setup?.settings ?? []} />
    </section>
  )
}
