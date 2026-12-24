// Connectivity page UX (ConnectivityPage, EmailAccountsPanel, Disclosure,
// WebSearchPanel embedded): provider states and buttons, empty state,
// one-heading collapsible sections, accessible labels, responsive layout.
// Pure logic is exercised directly; markup is checked on the sources (no DOM
// runtime in this test setup). No API or OAuth call is made.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  accountBadge, connectableProviders, historyStatus, integrationGroups, isRetiredSharedConnectorEntry, originMismatch,
  providerCard, webSearchState,
} from '../src/lib/emailAccounts.ts'
import { SHOW_HIDE, disclosureToggle } from '../src/lib/disclosure.ts'

const source = (path) => readFileSync(new URL(path, import.meta.url), 'utf8')
const page = source('../src/pages/ConnectivityPage.tsx')
const panel = source('../src/components/EmailAccountsPanel.tsx')
const disclosure = source('../src/components/Disclosure.tsx')
const webPanel = source('../src/components/WebSearchPanel.tsx')
const css = source('../src/index.css')
const permissionsPage = source('../src/pages/PermissionsPage.tsx')
const integrations = source('../src/components/EmailIntegrationsPanel.tsx')
const adminPage = source('../src/pages/AdminPage.tsx')
const settingsPage = source('../src/pages/SettingsPage.tsx')
const endpoints = source('../src/api/endpoints.ts')

const provider = (name, over = {}) => ({ provider: name, enabled: true, configured: true, pending: false,
  setup: { settings: [] }, ...over })

test('Gmail configured: ready to connect, primary action enabled', () => {
  const card = providerCard(provider('gmail'), 0)
  assert.deepEqual([card.label, card.tone, card.canConnect, card.action, card.reason],
    ['Disponible', 'ready', true, 'Connecter un compte Gmail', null])
  const more = providerCard(provider('gmail'), 2)
  assert.equal(more.label, '2 comptes connectés')
  assert.equal(more.action, 'Ajouter un autre compte Gmail')
  assert.equal(providerCard(provider('gmail', { pending: true }), 0).label, 'Connexion en cours')
})

test('Gmail not configured: disabled, amber, short administrator reason (details live in the help)', () => {
  const card = providerCard(provider('gmail', { configured: false, setup: { settings: [
    { name: 'GMAIL_OAUTH_CLIENT_ID', ok: false }, { name: 'GMAIL_OAUTH_CLIENT_SECRET', ok: false }] } }), 0)
  assert.equal(card.label, 'Configuration administrateur requise')
  assert.equal(card.tone, 'warn')
  assert.equal(card.canConnect, false)
  assert.match(card.reason, /^Configuration OAuth administrateur requise/)
  assert.doesNotMatch(card.reason, /GMAIL_OAUTH/, 'variable names are listed once, in the help')
})

test('Outlook configured and not configured, specific to its provider', () => {
  assert.equal(providerCard(provider('outlook'), 0).action, 'Connecter un compte Outlook')
  assert.equal(providerCard(provider('outlook'), 0).canConnect, true)
  const off = providerCard(provider('outlook', { configured: false }), 0)
  assert.equal(off.canConnect, false)
  assert.equal(off.label, 'Configuration administrateur requise')
})

test('Yahoo: developer access required, never offered in the connect dialog', () => {
  const card = providerCard(provider('yahoo', { enabled: false, configured: false }), 0)
  assert.deepEqual([card.label, card.tone, card.canConnect], ['Accès développeur requis', 'off', false])
  assert.match(card.reason, /Yahoo/)
  assert.equal(card.action, 'Yahoo Mail indisponible')
  const offered = connectableProviders([provider('yahoo', { enabled: false }), provider('imap'), provider('outlook'), provider('gmail')])
  assert.deepEqual(offered.map((p) => p.provider), ['gmail', 'outlook', 'imap'])
  assert.match(panel, /const options = connectableProviders\(providers\)/)
  assert.match(panel, /disabled=\{busy \|\| !card\.canConnect\}/)
})

test('the connect dialog offers implemented providers and keeps the OAuth and IMAP flows', () => {
  assert.match(panel, />\+ Connecter un compte email</)
  assert.match(panel, /<h3 id="connect-dialog-title">Connecter un compte email<\/h3>/)
  assert.match(panel, /aria-describedby=\{reason \? reasonId : undefined\}/)
  assert.match(panel, /onClick=\{\(\) => \(imap \? onImap\(\) : onConnect\(p\.provider\)\)\}/)
  assert.match(panel, /window\.location\.assign\(\(await startEmailOAuth\(provider, reconnect\)\)\.url\)/)
  assert.match(panel, /event\.key === 'Escape'/, 'the dialog closes with Escape')
  assert.match(css, /\.connectivity-page \.btn:disabled \{[^}]*opacity: 1;[^}]*cursor: not-allowed/)
  assert.match(css, /\.connectivity-page \.btn-primary \{ background: var\(--cx-primary\)/)
  assert.match(css, /--cx-primary: #1665b8/)
})

test('no account: an intentional empty state with exactly one connect button', () => {
  assert.match(panel, /Aucun compte email connecté/)
  assert.match(panel, /Connectez votre boîte Gmail, Outlook ou IMAP pour permettre à ORBIT de rechercher et résumer vos emails en lecture seule\./)
  const empty = panel.slice(panel.indexOf('className="email-empty"'), panel.indexOf('className="email-account-table-wrap"'))
  assert.equal((empty.match(/<button/g) || []).length, 1)
  assert.match(empty, /Connecter un compte email<\/button>/)
  assert.match(panel, /loaded && accounts\.length > 0 && <button className="btn btn-primary"/, 'header action only when the list is not empty')
})

test('"Mes comptes email": short read-only promise, compact list with the requested columns', () => {
  assert.match(panel, /<h2 id="email-hub-title">Mes comptes email<\/h2>/)
  assert.match(panel, /Les accès sont strictement en lecture seule :\s+ORBIT ne peut ni envoyer, ni modifier, ni supprimer vos emails\./)
  for (const column of ['Fournisseur', 'Compte', 'Statut', 'Permission', 'Dernière vérification']) {
    assert.match(panel, new RegExp(`<th scope="col">${column}</th>`))
    assert.match(panel, new RegExp(`data-label="${column}"`))
  }
  assert.match(panel, /a\.last_checked_at \? formatEmailDate\(a\.last_checked_at\) : 'Jamais'/)
})

test('accounts keep the supported actions and plain states', () => {
  for (const action of ['Actualiser', 'Tester', 'Reconnecter']) assert.match(panel, new RegExp(`>${action}<`))
  for (const action of ['Actualiser le statut', 'Définir comme principal', 'Autoriser le partage', 'Désactiver', 'Déconnecter']) {
    assert.match(panel, new RegExp(`'${action}'`))
  }
  assert.match(panel, /aria-haspopup="menu" aria-expanded=\{open\}/)
  assert.match(panel, /role="menuitem"/)
  assert.match(panel, /owned \? <div className="email-account-actions"[\s\S]*?: <span className="muted email-account-shared">Accès partagé<\/span>/,
    'a shared account offers no owner action')
  assert.equal(accountBadge({ status: 'token_expired_or_revoked', is_enabled: true }).label, 'Reconnexion nécessaire')
  assert.equal(accountBadge({ status: 'temporary_error', is_enabled: true }).tone, 'error')
  assert.equal(accountBadge({ status: 'connected', is_enabled: true }).label, 'Connecté')
})

test('disclosure toggle says the action it performs and exposes its state', () => {
  assert.deepEqual(disclosureToggle(false, SHOW_HIDE, 'p1'), { label: 'Afficher', 'aria-expanded': false, 'aria-controls': 'p1' })
  assert.deepEqual(disclosureToggle(true, SHOW_HIDE, 'p1'), { label: 'Masquer', 'aria-expanded': true, 'aria-controls': 'p1' })
  const web = { open: 'Configurer', close: 'Réduire' }
  assert.equal(disclosureToggle(false, web, 'w').label, 'Configurer')
  assert.equal(disclosureToggle(true, web, 'w').label, 'Réduire')
  assert.match(disclosure, /aria-expanded=\{toggle\['aria-expanded'\]\}/)
  assert.match(disclosure, /aria-controls=\{toggle\['aria-controls'\]\}/)
  assert.match(disclosure, /hidden=\{!open\}/)
  assert.match(disclosure, /\{open && children\}/, 'content mounted once, only when open')
  assert.match(disclosure, /useState\(defaultOpen\)/)
  assert.match(disclosure, /defaultOpen = false/, 'closed by default')
})

test('OAuth setup lives in Paramètres → Intégrations only: collapsed guides, exact URI, variable state, never a value', () => {
  for (const text of [/GMAIL_OAUTH|OUTLOOK_OAUTH|Google Cloud|Microsoft Entra|docker compose|\.env/]) {
    assert.doesNotMatch(panel, text, 'the user page shows no server setup')
    assert.doesNotMatch(page, text)
  }
  assert.doesNotMatch(adminPage, /EmailIntegrationsPanel|Intégrations email/, '/admin is about employees only')
  assert.match(settingsPage, /<EmailIntegrationsPanel \/>/)
  assert.match(integrations, /title="Guide de configuration"/)
  assert.doesNotMatch(integrations, /defaultOpen/)
  assert.match(integrations, /Gmail · Google Cloud OAuth/)
  assert.match(integrations, /Outlook · Microsoft Entra ID/)
  assert.match(integrations, /provider\.setup\?\.redirect_uri/)
  for (const name of ['GMAIL_OAUTH_CLIENT_ID', 'GMAIL_OAUTH_CLIENT_SECRET', 'OUTLOOK_OAUTH_CLIENT_ID', 'OUTLOOK_OAUTH_CLIENT_SECRET']) {
    assert.match(integrations, new RegExp(name))
  }
  assert.doesNotMatch(integrations, /CLIENT_SECRET=[^<\s]+/)
  assert.match(integrations, /s\.ok \? 'valide' : 'à renseigner'/, 'only the validity of each variable is shown')
  assert.match(panel, /Link to="\/settings#integrations"/, 'Directors are pointed to Paramètres → Intégrations')
  assert.match(panel, /isDirector\s*\n?\s*\? <p className="email-dialog-note">/, 'only Directors get the link')
  assert.match(css, /\.email-help-guides \{ display: grid; grid-template-columns: repeat\(2, minmax\(0, 1fr\)\)/)
})

test('IMAP has a real TLS-aware form connected to the account API', () => {
  assert.match(panel, /Ajouter un compte IMAP/)
  assert.match(panel, /role="dialog" aria-modal="true"/)
  assert.match(panel, /Mode TLS/)
  assert.match(panel, /Tester et enregistrer/)
  assert.match(panel, /addIMAPAccount\(imapForm\)/)
  assert.match(panel, /searchIMAPAccount\(selected/)
})

test('Web search: one heading, one toggle (Configurer / Réduire), configuration rendered once', () => {
  assert.match(page, /<Disclosure className="connectivity-web" title=\{webCard\.name\}/)
  assert.match(page, /labels=\{\{ open: 'Configurer', close: '[^']+' \}\} canToggle=\{user\?\.role === 'DIRECTOR'\}/)
  assert.match(page, /<WebSearchPanel embedded \/>/)
  assert.equal((page.match(/<WebSearchPanel/g) || []).length, 1)
  assert.doesNotMatch(page, /webOpen/)
  // embedded: no second "Recherche Web" heading inside the panel
  assert.match(webPanel, /\{!embedded && \(\s*<div className="engine-panel-head">/)
})

test('secondary sections are collapsible; removed blocks stay off this page', () => {
  assert.doesNotMatch(page, /Connecteur email partag|Compte Email g.n.rique|SMTP|sendConnectorEmail/)
  assert.match(page, /title="Historique des exécutions et erreurs"/)
  assert.doesNotMatch(page, /WhatsApp Click to Chat|whatsappContacts|Connecteurs à venir|<details/)
  assert.ok(page.indexOf('<EmailAccountsPanel />') < page.indexOf('connectivity-web'), 'mailboxes first')
})

test('retired shared connector entries stay in the history, labelled as history', () => {
  assert.equal(isRetiredSharedConnectorEntry({ connector: 'email_imap', action: 'CONNECTOR_TEST' }), true)
  assert.equal(isRetiredSharedConnectorEntry({ connector: 'redacted', action: 'EMAIL_SEND' }), true)
  assert.equal(isRetiredSharedConnectorEntry({ connector: 'redacted', action: 'EMAIL_SEARCH' }), false, 'also used by personal mailboxes')
  assert.equal(isRetiredSharedConnectorEntry({ connector: 'web_search', action: 'CONNECTOR_TEST' }), false)
  assert.match(page, /isRetiredSharedConnectorEntry\(entry\)/)
  assert.match(page, /Ancien connecteur email partagé/)
  assert.match(page, /Historique · retiré/)
})

test('page overview has a recoverable refresh state and history labels incidents', () => {
  assert.match(page, /connectivityOverview\(\)/)
  assert.match(page, /Réessayer/)
  assert.match(page, /aria-busy=\{refreshing\}/)
  assert.match(panel, /email-hub-header[\s\S]*?onClick=\{\(\) => void run\(reload\)\}>Actualiser/)
  assert.doesNotMatch(page, /Actualiser les services/)
  assert.match(page, /connectivity-history-status status-\$\{entry\.status\.toLowerCase\(\)\}/)
  assert.match(page, /<caption className="sr-only">Historique des actions de connectivité/)
  assert.match(css, /\.connectivity-history-status\.status-error \{ color: var\(--deny\)/)
  assert.match(css, /\.connectivity-history-status\.status-deny \{ color: #7a4b00/)
})

test('connectivity page uses the central workspace width with a responsive gutter', () => {
  assert.match(css, /\.connectivity-page \{[\s\S]*?width: min\(calc\(100% - 48px\), 1600px\);[\s\S]*?max-width: 1600px;/)
  assert.match(css, /@media \(max-width: 700px\) \{\s*\.connectivity-page \{ width: calc\(100% - 32px\);/)
  assert.match(css, /--page-max: \d+px;/)
  assert.match(css, /\.page \{[\s\S]*?max-width: var\(--page-max\);/, 'the global width cap exists but is overridden by the page scope')
})

test('mail search explains a successful search with no matching messages', () => {
  assert.match(panel, /searched && hits\.length === 0/)
  assert.match(panel, /Aucun email ne correspond à ces critères pour ce compte/)
  assert.match(panel, /role="status"/)
  assert.match(css, /\.email-search-empty/)
})

test('responsive: table on desktop and tablet, labelled cards and full-width actions on mobile', () => {
  assert.doesNotMatch(css, /\.email-provider-grid|\.email-provider-card/, 'the large provider cards are gone')
  // the list follows the width it really has (sidebar expanded or collapsed), not the screen width
  assert.match(css, /\.email-hub \{[^}]*container: mailboxes \/ inline-size;/)
  assert.match(css, /@container mailboxes \(max-width: 860px\) \{[\s\S]*?\.email-account-table, \.email-account-table tbody, \.email-account-table tr, \.email-account-table td \{ display: block; width: 100%; \}/)
  assert.match(css, /\.email-account-table td:nth-child\(n\+3\)::before \{ content: attr\(data-label\)/)
  assert.match(css, /\.email-hub-header-actions \.btn-primary \{ flex: 1 1 auto;/)
  assert.match(css, /\.connectivity-page-header \{ flex-direction: column; \}/)
  assert.match(css, /\.sr-only \{ position: absolute; width: 1px; height: 1px;/, 'captions marked sr-only are really hidden')
})

test('accessible labels on the search form and grouped account actions', () => {
  for (const label of ['Compte', 'Mots-clés', 'Expéditeur', 'Depuis le']) assert.match(panel, new RegExp(`<label>${label}<`))
  assert.match(panel, /role="group" aria-label=\{`Actions pour \$\{a\.email_address\}`\}/)
  assert.match(panel, /aria-labelledby=\{view === 'imap' \? 'imap-dialog-title' : 'connect-dialog-title'\}/)
})

test('the page must be opened on the redirect URI origin for OAuth to come back', () => {
  const uri = 'http://localhost:8081/api/connectivity/gmail/callback'
  assert.equal(originMismatch(uri, 'http://localhost:8081'), null)
  assert.equal(originMismatch(uri, 'http://127.0.0.1:8081'), 'http://localhost:8081')
})

test('email sharing is per account, consent gated, and revocable from Permissions', () => {
  assert.match(panel, /setEmailSharingConsent\(a\.id, !a\.owner_consent\)/)
  assert.match(panel, /ownership !== 'shared'/)
  assert.match(permissionsPage, /Accorder ces droits sur ce compte/)
  assert.match(permissionsPage, /adminRevokeEmailAccess\(selectedEmail,\s*g\.id\)/)
  assert.match(permissionsPage, /email\.account\.list/)
  assert.match(endpoints, /sharing-consent/)
  assert.match(endpoints, /email-accounts\/\$\{id\}\/grants/)
})

test('three levels: mailboxes first, then external services, then the collapsed Director history', () => {
  const mail = page.indexOf('<EmailAccountsPanel />')
  const services = page.indexOf('Services externes')
  const history = page.indexOf('Historique des exécutions et erreurs')
  assert.ok(mail > 0 && mail < services && services < history)
  assert.match(page, /user\?\.role === 'DIRECTOR' && data && <section/)
  assert.doesNotMatch(page, /defaultOpen/, 'history and web configuration are collapsed by default')
  assert.match(page, /icon=\{<IconSearch size=\{18\} \/>\}/)
  assert.match(page, /Recherche d’informations récentes sur Internet, utilisée par l’assistant selon les réglages de l’administrateur\./)
})

test('account and web statuses use the requested plain labels from real server states', () => {
  assert.equal(accountBadge({ status: 'temporary_error', is_enabled: true }).label, 'Erreur temporaire')
  assert.equal(accountBadge({ status: 'pending', is_enabled: true }).label, 'Connexion en cours')
  assert.equal(accountBadge({ status: 'config_required', is_enabled: true }).label, 'Configuration administrateur requise')
  assert.equal(accountBadge({ status: 'connected', is_enabled: false }).label, 'Désactivé')
  assert.equal(accountBadge({ status: 'mystery', status_label: 'État serveur', is_enabled: true }).label, 'État serveur',
    'an unknown state is shown as the server names it')
  assert.deepEqual(['connected', 'configured', 'disabled', 'connection_error'].map((s) => webSearchState(s).label),
    ['Activée', 'Configurée · à tester', 'Désactivée', 'Erreur de connexion'])
})

test('history status is written, not only coloured', () => {
  assert.deepEqual(historyStatus('ALLOW'), { label: 'Succès', icon: '✓', tone: 'ok' })
  assert.equal(historyStatus('ERROR').label, 'Erreur')
  assert.equal(historyStatus('DENY').label, 'Refusé')
  for (const column of ['Date', 'Utilisateur', 'Connecteur', 'Action', 'État', 'Erreur', 'Référence']) {
    assert.match(page, new RegExp(`<th scope="col">${column}</th>`))
  }
  assert.match(css, /\.connector-history-wrap \{ overflow-x: auto;/, 'the table scrolls inside its frame on small screens')
})

const ok = (name) => ({ name, ok: true })
const byLabel = (checks) => Object.fromEntries(checks.map((c) => [c.label, [c.state, c.detail]]))
const oauthProviders = [
  { provider: 'gmail', configured: true, enabled: true,
    setup: { redirect_uri: 'http://localhost:8081/cb/gmail', settings: [ok('GMAIL_OAUTH_REDIRECT_URI'), ok('EMAIL_TOKEN_ENCRYPTION_KEY')] } },
  { provider: 'outlook', configured: false, enabled: true,
    setup: { redirect_uri: null, settings: [{ name: 'OUTLOOK_OAUTH_REDIRECT_URI', ok: false }] } },
  { provider: 'yahoo', configured: false, enabled: false, setup: { settings: [] } },
]

test('integration groups come from variable validity flags only and never guess', () => {
  const groups = integrationGroups(oauthProviders, null)
  assert.deepEqual(byLabel(groups.auth), { 'Gmail OAuth': ['ok', 'Configuré'], 'Microsoft OAuth': ['missing', 'Configuration requise'] })
  assert.deepEqual(groups.redirects.map((c) => [c.label, c.state, c.value]),
    [['Gmail', 'ok', 'http://localhost:8081/cb/gmail'], ['Microsoft', 'missing', null]])
  assert.deepEqual(byLabel(groups.infra)['Chiffrement des jetons'], ['ok', 'Clé valide'])
  for (const block of ['Authentification email', 'Infrastructure et sécurité', 'URI de redirection']) {
    assert.match(integrations, new RegExp(`>${block}</h3>`))
  }
})

test('IMAP: connector availability, server configuration and connected accounts are three distinct statuses', () => {
  // 1. backend without the connector (the image deployed on 26/10): unavailable, never "available"
  let infra = byLabel(integrationGroups(oauthProviders, null).infra)
  assert.deepEqual(infra['Connecteur IMAP individuel'], ['unavailable', 'Absent du backend déployé'])
  assert.deepEqual(infra['Configuration IMAP'], ['unavailable', 'Fonctionnalité indisponible'])
  assert.deepEqual(infra['Comptes IMAP connectés'], ['unknown', 'Non communiqué par le backend déployé'])
  // 2. connector present, key valid: available to users - and 0 accounts is not "connected"
  const imapOk = { provider: 'imap', configured: true, enabled: true, setup: { settings: [ok('EMAIL_TOKEN_ENCRYPTION_KEY')] } }
  infra = byLabel(integrationGroups([...oauthProviders, imapOk], 0).infra)
  assert.deepEqual(infra['Connecteur IMAP individuel'], ['ok', 'Présent sur le backend'])
  assert.deepEqual(infra['Configuration IMAP'], ['ok', 'Disponible pour les utilisateurs'])
  assert.deepEqual(infra['Comptes IMAP connectés'], ['info', '0 compte'])
  assert.ok(!Object.values(infra).some(([, detail]) => /^Connecté/.test(detail)), 'a configured provider is never shown as connected')
  // 3. connector present, key missing or invalid: server configuration required
  const imapNoKey = { provider: 'imap', configured: false, enabled: true, setup: { settings: [{ name: 'EMAIL_TOKEN_ENCRYPTION_KEY', ok: false }] } }
  infra = byLabel(integrationGroups([...oauthProviders, imapNoKey], 2).infra)
  assert.deepEqual(infra['Configuration IMAP'], ['missing', 'Configuration serveur requise'])
  assert.deepEqual(infra['Comptes IMAP connectés'], ['info', '2 comptes'])
})

test('Paramètres → Intégrations is a Director-only tab at a stable URL; other roles never mount it', () => {
  assert.match(settingsPage, /const INTEGRATIONS_HASH = '#integrations'/)
  assert.match(settingsPage, /const director = user\.role === 'DIRECTOR'/)
  assert.match(settingsPage, /const tab = director && wantsIntegrations \? 'integrations' : 'account'/)
  assert.match(settingsPage, /\{director && <div className="settings-tabs" role="tablist"/)
  assert.match(settingsPage, /tab === 'integrations'\s*\n?\s*\? <div role="tabpanel" id="settings-panel-integrations"[^>]*><EmailIntegrationsPanel \/>/)
  assert.match(settingsPage, /La section Intégrations est réservée au rôle Directeur\./)
})
