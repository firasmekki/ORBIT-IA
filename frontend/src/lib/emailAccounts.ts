// Personal mailboxes: labels and messages shared by the Connectivity page
// (EmailAccountsPanel) and the chat cards (EmailResultsBlock). Pure functions,
// tested in tests/emailAccounts.test.mjs.

export const EMAIL_STATUS_LABEL: Record<string, string> = {
  not_configured: 'Non configuré',
  config_required: 'Configuration requise',
  pending: 'Connexion en attente',
  ready: 'Prêt à connecter',
  authorization_required: 'Autorisation requise',
  connected: 'Connecté',
  token_expired_or_revoked: 'Jeton expiré ou révoqué',
  policy_blocked: 'Bloqué par une politique',
  temporary_error: 'Erreur temporaire',
  disconnected: 'Compte déconnecté',
}

export const TOKEN_STATE_LABEL: Record<string, string> = {
  valid: 'Jeton valide',
  expired_refreshable: 'Jeton expiré, renouvelé automatiquement à la prochaine lecture',
  absent: 'Aucun jeton',
}

/** ?email_oauth=<code> set by the backend callback - never a provider message. */
const OAUTH_OUTCOME: Record<string, string> = {
  connected: 'Compte connecté en lecture seule. Vous pouvez demander vos derniers emails directement dans le chat.',
  oauth_state_invalid: 'OAuth : la demande d’autorisation est invalide. Recommencez la connexion depuis ORBIT.',
  oauth_state_expired: 'OAuth : la demande d’autorisation a expiré (10 minutes). Recommencez la connexion.',
  oauth_browser_mismatch: 'OAuth : la connexion a été terminée dans un autre navigateur. Recommencez depuis ce navigateur.',
  oauth_denied: 'OAuth : l’autorisation a été refusée chez le fournisseur.',
  oauth_exchange_failed: 'OAuth : le fournisseur a refusé l’échange du code d’autorisation.',
  oauth_config_invalid: 'Configuration OAuth du serveur invalide.',
  permission_missing: 'Permission : la lecture des emails n’a pas été accordée. Recommencez en cochant l’accès en lecture.',
  tenant_policy_blocked: 'Politique Microsoft : votre organisation exige l’approbation d’un administrateur pour cette application.',
  account_mismatch: 'OAuth : le compte choisi n’est pas celui à reconnecter.',
  provider_unavailable: 'Fournisseur momentanément indisponible. Réessayez plus tard.',
  network_error: 'Réseau : le fournisseur est injoignable.',
  timeout: 'Réseau : le fournisseur n’a pas répondu à temps.',
  provider_disabled: 'Ce fournisseur n’est pas encore activé.',
}

export function oauthOutcomeMessage(code: string | null, providerLabel?: string): { ok: boolean; text: string } | null {
  if (!code) return null
  const text = OAUTH_OUTCOME[code] ?? 'La connexion a échoué.'
  return { ok: code === 'connected', text: providerLabel ? `${providerLabel} — ${text}` : text }
}

export const PROVIDER_LABEL: Record<string, string> = { gmail: 'Gmail', outlook: 'Outlook', yahoo: 'Yahoo Mail', imap: 'IMAP' }

export const PROVIDER_TITLE: Record<string, string> = {
  gmail: 'Gmail / Google Workspace',
  outlook: 'Outlook / Hotmail / Microsoft 365',
  yahoo: 'Yahoo Mail',
  imap: 'Autre compte IMAP',
}

export type Tone = 'ready' | 'progress' | 'ok' | 'warn' | 'error' | 'off'

/** The read scope requested, short form for the provider cards. */
export const PROVIDER_SCOPE: Record<string, string> = { gmail: 'gmail.readonly', outlook: 'Mail.Read', yahoo: 'mail-r' }

export interface ProviderLike {
  provider: string
  enabled: boolean
  configured: boolean
  pending: boolean
  setup?: { settings: { name: string; ok: boolean }[] } | null
}

/** What a provider card shows, and whether its button may start OAuth. A
 * provider that is not configured is never presented as connectable. */
export function providerCard(p: ProviderLike, connectedCount: number): {
  label: string; tone: Tone; canConnect: boolean; action: string; reason: string | null
} {
  const name = PROVIDER_LABEL[p.provider] ?? p.provider
  const action = connectedCount > 0 ? `Ajouter un autre compte ${name}` : `Connecter un compte ${name}`
  if (!p.enabled) {
    return { label: 'Accès développeur requis', tone: 'off', canConnect: false, action: `${name} indisponible`,
      reason: 'Sera activé dès que Yahoo aura accordé l’accès développeur à ORBIT.' }
  }
  if (!p.configured) {
    // Variable names live in Administration → Intégrations email only.
    return { label: 'Configuration administrateur requise', tone: 'warn', canConnect: false, action,
      reason: 'Configuration OAuth administrateur requise.' }
  }
  if (p.pending) return { label: 'Connexion en cours', tone: 'progress', canConnect: true, action, reason: null }
  if (connectedCount > 0) {
    return { label: `${connectedCount} compte${connectedCount > 1 ? 's' : ''} connecté${connectedCount > 1 ? 's' : ''}`, tone: 'ok', canConnect: true, action, reason: null }
  }
  return { label: 'Disponible', tone: 'ready', canConnect: true, action, reason: null }
}

/** One line under each provider of the connect dialog. */
export const PROVIDER_DESCRIPTION: Record<string, string> = {
  gmail: 'Comptes Gmail et Google Workspace, autorisés chez Google.',
  outlook: 'Comptes Outlook.com et Microsoft 365, autorisés chez Microsoft.',
  imap: 'Tout autre fournisseur compatible IMAP, avec TLS obligatoire.',
}

/** The badge of one connected account, in plain words. */
export function accountBadge(account: { status: string; is_enabled: boolean; status_label?: string }): { label: string; tone: Tone; reconnect: boolean } {
  if (!account.is_enabled) return { label: 'Désactivé', tone: 'off', reconnect: false }
  switch (account.status) {
    case 'connected': return { label: 'Connecté', tone: 'ok', reconnect: false }
    case 'pending': return { label: 'Connexion en cours', tone: 'progress', reconnect: false }
    case 'config_required':
    case 'not_configured': return { label: 'Configuration administrateur requise', tone: 'warn', reconnect: false }
    case 'policy_blocked': return { label: 'Approbation administrateur requise', tone: 'warn', reconnect: true }
    case 'authorization_required':
    case 'token_expired_or_revoked': return { label: 'Reconnexion nécessaire', tone: 'warn', reconnect: true }
    case 'temporary_error': return { label: 'Erreur temporaire', tone: 'error', reconnect: false }
    // An unknown state is shown as the server names it, never guessed.
    default: return { label: account.status_label || EMAIL_STATUS_LABEL[account.status] || account.status, tone: 'error', reconnect: false }
  }
}

/** Web search connector state (app/connectivity/registry.py) → label + tone. */
export function webSearchState(state: string): { label: string; tone: Tone } {
  switch (state) {
    case 'connected': return { label: 'Activée', tone: 'ok' }
    case 'configured': return { label: 'Configurée · à tester', tone: 'ready' }
    case 'disabled': return { label: 'Désactivée', tone: 'off' }
    case 'not_configured': return { label: 'Non configurée', tone: 'warn' }
    case 'auth_expired': return { label: 'Erreur · clé refusée', tone: 'error' }
    case 'connection_error': return { label: 'Erreur de connexion', tone: 'error' }
    default: return { label: state, tone: 'off' }
  }
}

/** Connectivity history decision → written label (never colour only). */
export function historyStatus(status: string): { label: string; icon: string; tone: 'ok' | 'error' | 'warn' | 'neutral' } {
  switch (status.toUpperCase()) {
    case 'ALLOW': return { label: 'Succès', icon: '✓', tone: 'ok' }
    case 'ERROR': return { label: 'Erreur', icon: '!', tone: 'error' }
    case 'DENY': return { label: 'Refusé', icon: '✕', tone: 'warn' }
    default: return { label: status, icon: '•', tone: 'neutral' }
  }
}

/** ok: working · missing: server configuration required · unavailable: not
 * provided by the deployed backend · unknown: not reported · info: fact. */
export type CheckState = 'ok' | 'missing' | 'unavailable' | 'unknown' | 'info'
export type IntegrationCheck = { label: string; state: CheckState; detail: string; value?: string | null }
type ProviderInfo = { provider: string; configured: boolean; enabled: boolean;
  setup?: { redirect_uri?: string | null; settings: { name: string; ok: boolean }[] } | null }

/** Settings → Intégrations, built only from GET /connectivity/email-accounts
 * `providers` (validity flags, never values) and, when the backend offers it,
 * the Director account list. Server configuration, connector availability and
 * accounts actually connected by users are three different things; a check
 * the server does not report is never assumed. */
export function integrationGroups(providers: ProviderInfo[], imapAccounts: number | null): {
  auth: IntegrationCheck[]; infra: IntegrationCheck[]; redirects: IntegrationCheck[]
} {
  const find = (id: string) => providers.find((p) => p.provider === id)
  const setting = (name: string) => providers.flatMap((p) => p.setup?.settings ?? []).find((s) => s.name === name)
  const oauth = (id: string, label: string): IntegrationCheck => {
    const p = find(id)
    if (!p) return { label, state: 'unknown', detail: 'Non signalé par le serveur' }
    if (!p.enabled) return { label, state: 'unavailable', detail: 'Désactivé' }
    return p.configured ? { label, state: 'ok', detail: 'Configuré' } : { label, state: 'missing', detail: 'Configuration requise' }
  }
  const redirect = (id: string, label: string, name: string): IntegrationCheck => {
    const flag = setting(name)
    const value = find(id)?.setup?.redirect_uri ?? null
    if (!flag) return { label, state: 'unknown', detail: 'Non signalé par le serveur', value }
    return flag.ok ? { label, state: 'ok', detail: 'Valide', value } : { label, state: 'missing', detail: 'Invalide ou absente', value }
  }
  const key = setting('EMAIL_TOKEN_ENCRYPTION_KEY')
  const imap = find('imap')
  const imapKey = imap?.setup?.settings.find((s) => s.name === 'EMAIL_TOKEN_ENCRYPTION_KEY')
  return {
    auth: [oauth('gmail', 'Gmail OAuth'), oauth('outlook', 'Microsoft OAuth')],
    infra: [
      !key ? { label: 'Chiffrement des jetons', state: 'unknown', detail: 'Non signalé par le serveur' }
        : key.ok ? { label: 'Chiffrement des jetons', state: 'ok', detail: 'Clé valide' }
          : { label: 'Chiffrement des jetons', state: 'missing', detail: 'Clé absente ou invalide' },
      // 1. is the connector in the deployed backend at all?
      imap ? { label: 'Connecteur IMAP individuel', state: 'ok', detail: 'Présent sur le backend' }
        : { label: 'Connecteur IMAP individuel', state: 'unavailable', detail: 'Absent du backend déployé' },
      // 2. can users connect an IMAP account (server configuration)?
      !imap ? { label: 'Configuration IMAP', state: 'unavailable', detail: 'Fonctionnalité indisponible' }
        : imap.configured && (imapKey?.ok ?? true) ? { label: 'Configuration IMAP', state: 'ok', detail: 'Disponible pour les utilisateurs' }
          : { label: 'Configuration IMAP', state: 'missing', detail: 'Configuration serveur requise' },
      // 3. accounts actually connected by users - never inferred from 1 or 2
      imapAccounts === null ? { label: 'Comptes IMAP connectés', state: 'unknown', detail: 'Non communiqué par le backend déployé' }
        : { label: 'Comptes IMAP connectés', state: 'info', detail: `${imapAccounts} compte${imapAccounts > 1 ? 's' : ''}` },
      imap ? { label: 'Réseau et TLS (IMAP)', state: 'info', detail: 'TLS obligatoire · destinations privées bloquées par défaut' }
        : { label: 'Réseau et TLS (IMAP)', state: 'unavailable', detail: 'Sans objet' },
    ],
    redirects: [redirect('gmail', 'Gmail', 'GMAIL_OAUTH_REDIRECT_URI'), redirect('outlook', 'Microsoft', 'OUTLOOK_OAUTH_REDIRECT_URI')],
  }
}

/** Providers offered in "Connecter un compte email": implemented ones only.
 * Yahoo (enabled=false until Yahoo grants developer access) is never offered. */
export function connectableProviders<T extends { provider: string; enabled: boolean }>(providers: T[]): T[] {
  const order = ['gmail', 'outlook', 'imap']
  return providers.filter((p) => p.enabled && order.includes(p.provider))
    .sort((a, b) => order.indexOf(a.provider) - order.indexOf(b.provider))
}

/** Connectivity history rows written by the retired shared IMAP/SMTP
 * connector: shown as history, never as a configured mailbox. */
export function isRetiredSharedConnectorEntry(entry: { connector: string | null; action: string }): boolean {
  return entry.connector === 'email_imap' || /^EMAIL_SEND/.test(entry.action)
}

/** OAuth binds the authorization to a cookie of the page's own address: it
 * only comes back if ORBIT is opened on the same origin as the redirect URI. */
export function originMismatch(redirectUri: string | null | undefined, currentOrigin: string): string | null {
  if (!redirectUri) return null
  try {
    const expected = new URL(redirectUri).origin
    return expected === currentOrigin ? null : expected
  } catch {
    return null
  }
}

/** The display name when the provider gave one, otherwise the address - never a guess. */
export function senderLabel(sender: { address: string; name: string | null } | null | undefined): string {
  if (!sender) return 'Expéditeur inconnu'
  return sender.name ? `${sender.name} <${sender.address}>` : sender.address
}

export function formatEmailDate(value: string | null | undefined, timeZone?: string): string {
  if (!value) return 'Date inconnue'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return 'Date inconnue'
  try {
    return date.toLocaleString('fr-FR', { timeZone, dateStyle: 'short', timeStyle: 'short' })
  } catch {
    return date.toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' })
  }
}

export function formatBytes(size: number | null | undefined): string {
  if (size == null) return ''
  if (size < 1024) return `${size} o`
  if (size < 1024 * 1024) return `${Math.round(size / 1024)} Ko`
  return `${(size / (1024 * 1024)).toFixed(1)} Mo`
}

/** Only https links from the provider are rendered as links. */
export function safeExternalLink(url: string | null | undefined): string | null {
  if (!url) return null
  try {
    return new URL(url).protocol === 'https:' ? url : null
  } catch {
    return null
  }
}

export function browserTimeZone(): string | undefined {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || undefined
  } catch {
    return undefined
  }
}
