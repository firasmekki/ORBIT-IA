// Personal mailboxes in the UI (lib/emailAccounts, EmailAccountsPanel,
// EmailResultsBlock): read-only, facts never guessed, no send control.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  EMAIL_STATUS_LABEL, formatBytes, oauthOutcomeMessage, safeExternalLink, senderLabel,
} from '../src/lib/emailAccounts.ts'
import { answerModeLabel } from '../src/lib/answerMode.ts'

const source = (path) => readFileSync(new URL(path, import.meta.url), 'utf8')

test('the sender is the provider display name, else the address - never a guess', () => {
  assert.equal(senderLabel({ address: 'factures@exemple.tn', name: 'Service Factures' }), 'Service Factures <factures@exemple.tn>')
  assert.equal(senderLabel({ address: 'factures@exemple.tn', name: null }), 'factures@exemple.tn')
  assert.equal(senderLabel(null), 'Expéditeur inconnu')
})

test('every connection state the backend reports has a readable label', () => {
  for (const state of ['not_configured', 'config_required', 'pending', 'authorization_required', 'connected',
    'token_expired_or_revoked', 'policy_blocked', 'temporary_error', 'disconnected']) {
    assert.ok(EMAIL_STATUS_LABEL[state], state)
  }
})

test('OAuth return codes are explained by category, unknown ones generically', () => {
  assert.equal(oauthOutcomeMessage('connected', 'Gmail').ok, true)
  assert.match(oauthOutcomeMessage('tenant_policy_blocked').text, /Politique Microsoft/)
  assert.match(oauthOutcomeMessage('permission_missing').text, /Permission/)
  assert.match(oauthOutcomeMessage('oauth_state_expired').text, /OAuth/)
  assert.equal(oauthOutcomeMessage('<script>').text, 'La connexion a échoué.')
  assert.equal(oauthOutcomeMessage(null), null)
})

test('only https provider links are rendered', () => {
  assert.equal(safeExternalLink('https://outlook.office365.com/owa/?ItemID=x'), 'https://outlook.office365.com/owa/?ItemID=x')
  assert.equal(safeExternalLink('javascript:alert(1)'), null)
  assert.equal(safeExternalLink('http://example.test'), null)
  assert.equal(safeExternalLink(null), null)
})

test('attachment sizes are shown, never downloaded', () => {
  assert.equal(formatBytes(512), '512 o')
  assert.equal(formatBytes(81234), '79 Ko')
  assert.equal(formatBytes(null), '')
})

test('mailbox answers are labelled read-only and local', () => {
  assert.match(answerModeLabel('email'), /lecture seule/)
})

test('no personal mailbox UI offers to send, reply, forward or delete', () => {
  const panel = source('../src/components/EmailAccountsPanel.tsx')
  const cards = source('../src/components/EmailResultsBlock.tsx')
  const endpoints = source('../src/api/endpoints.ts')
  for (const text of [panel, cards]) {
    assert.doesNotMatch(text, /Envoyer|Répondre|Transférer|Supprimer l|send\(|sendGmail|prepareGmailSend/)
  }
  assert.doesNotMatch(endpoints, /gmail\/send|sendGmail|prepareGmailSend|enable_send/)
  assert.doesNotMatch(source('../src/pages/ConnectivityPage.tsx'), /gmail_oauth|startGmailOAuth|Autoriser l'envoi/)
})

import { accountBadge, originMismatch, providerCard } from '../src/lib/emailAccounts.ts'

const gmail = (over = {}) => ({ provider: 'gmail', enabled: true, configured: true, pending: false,
  setup: { settings: [{ name: 'GMAIL_OAUTH_CLIENT_ID', ok: true }, { name: 'GMAIL_OAUTH_CLIENT_SECRET', ok: true }] }, ...over })

test('an unconfigured provider cannot be connected and says what the administrator must set', () => {
  const card = providerCard(gmail({ configured: false, setup: { settings: [
    { name: 'GMAIL_OAUTH_CLIENT_ID', ok: false }, { name: 'GMAIL_OAUTH_CLIENT_SECRET', ok: false },
    { name: 'EMAIL_TOKEN_ENCRYPTION_KEY', ok: true }] } }), 0)
  assert.equal(card.label, 'À configurer')
  assert.equal(card.canConnect, false)
  assert.match(card.reason, /GMAIL_OAUTH_CLIENT_ID, GMAIL_OAUTH_CLIENT_SECRET/)
  assert.doesNotMatch(card.reason, /EMAIL_TOKEN_ENCRYPTION_KEY/)
  assert.match(card.reason, /Comment activer/)
})

test('a configured provider is ready, then offers to add another account', () => {
  assert.deepEqual(
    [providerCard(gmail(), 0).label, providerCard(gmail(), 0).canConnect, providerCard(gmail(), 0).action],
    ['Prêt à connecter', true, 'Connecter un compte Gmail'])
  const two = providerCard(gmail(), 2)
  assert.equal(two.label, '2 comptes connectés')
  assert.equal(two.action, 'Ajouter un autre compte Gmail')
  assert.equal(providerCard(gmail({ pending: true }), 0).label, 'Connexion en cours')
  assert.equal(providerCard({ ...gmail(), provider: 'outlook' }, 0).action, 'Connecter un compte Outlook')
})

test('Yahoo is never presented as connectable', () => {
  const yahoo = providerCard({ provider: 'yahoo', enabled: false, configured: false, pending: false, setup: { settings: [] } }, 0)
  assert.equal(yahoo.label, 'Indisponible')
  assert.equal(yahoo.canConnect, false)
  assert.match(yahoo.reason, /Yahoo/)
  assert.doesNotMatch(yahoo.reason, /mot de passe d’application/)
})

test('account badges speak plainly and ask for a reconnection only when useful', () => {
  assert.deepEqual(accountBadge({ status: 'connected', is_enabled: true }), { label: 'Connecté', tone: 'ok', reconnect: false })
  assert.equal(accountBadge({ status: 'token_expired_or_revoked', is_enabled: true }).label, 'Reconnexion nécessaire')
  assert.equal(accountBadge({ status: 'authorization_required', is_enabled: true }).reconnect, true)
  assert.match(accountBadge({ status: 'policy_blocked', is_enabled: true }).label, /administrateur/)
  assert.equal(accountBadge({ status: 'temporary_error', is_enabled: true }).label, 'Erreur')
  assert.equal(accountBadge({ status: 'connected', is_enabled: false }).label, 'Désactivé')
})

test('the page must be opened on the redirect URI origin for OAuth to come back', () => {
  const uri = 'http://localhost:8081/api/connectivity/gmail/callback'
  assert.equal(originMismatch(uri, 'http://localhost:8081'), null)
  assert.equal(originMismatch(uri, 'http://127.0.0.1:8081'), 'http://localhost:8081')
  assert.equal(originMismatch(uri, 'http://localhost:5173'), 'http://localhost:8081')
  assert.equal(originMismatch(null, 'http://localhost:8081'), null)
})

test('the connectivity page is focused on personal mailboxes', () => {
  const page = source('../src/pages/ConnectivityPage.tsx')
  const panel = source('../src/components/EmailAccountsPanel.tsx')
  assert.doesNotMatch(page, /WhatsApp Click to Chat|whatsappContacts|prepareWhatsApp|Connecteurs à venir|connector-grid-future/)
  assert.match(page, /Connecteur email partagé — Administration/)
  assert.match(page, /<details className="card connector-history/)
  assert.ok(page.indexOf('<EmailAccountsPanel />') < page.indexOf('webCard &&'), 'mailboxes come first')
  // setup help: exact callback URI from the backend, collapsed by default, no secret input in the browser
  assert.match(panel, /Comment activer la connexion email \?/)
  assert.match(panel, /provider\.setup\?\.redirect_uri/)
  assert.doesNotMatch(panel, /<details[^>]*email-help[^>]*open/)
  assert.doesNotMatch(panel, /type="password"|CLIENT_SECRET=|client_secret/)
})
