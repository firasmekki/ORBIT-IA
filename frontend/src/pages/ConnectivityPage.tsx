import { useEffect, useState } from 'react'
import { connectivityOverview, type ConnectivitySnapshot } from '../api/endpoints'
import { EmailAccountsPanel } from '../components/EmailAccountsPanel'
import { Disclosure } from '../components/Disclosure'
import { IconSearch } from '../components/Icons'
import { WebSearchPanel } from '../components/WebSearchPanel'
import { useAuth } from '../context/AuthContext'
import { historyStatus, isRetiredSharedConnectorEntry, webSearchState } from '../lib/emailAccounts'

/** Connectivité: 1. the user's mailboxes (main task), 2. external services
 * actually available (web search), 3. Director-only execution history,
 * collapsed by default. No server setup is shown here (see Administration). */
export function ConnectivityPage() {
  const { user } = useAuth()
  const [data, setData] = useState<ConnectivitySnapshot | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [refreshing, setRefreshing] = useState(false)
  async function refresh() {
    setRefreshing(true)
    setError(null)
    try { setData(await connectivityOverview()) }
    catch (e) { setError(e instanceof Error ? e.message : 'Connectivité indisponible.') }
    finally { setRefreshing(false) }
  }
  useEffect(() => { void refresh() }, [])

  const header = <div className="page-header connectivity-page-header">
    <div><h1>Connectivité</h1><p>Vos comptes email en lecture seule et les services externes utilisés par l’assistant.</p></div>
  </div>
  const loadError = error && <div className="connectivity-load-error" role="alert"><p>{error}</p>
    <button className="btn" type="button" disabled={refreshing} onClick={() => void refresh()}>{refreshing ? 'Actualisation…' : 'Réessayer'}</button></div>

  const webCard = data?.connectors.find((item) => item.id === 'web_search')
  const web = webCard ? webSearchState(webCard.state) : null
  const webError = webCard && (webCard.error || (webCard.last_status?.error ? String(webCard.last_status.error) : null))
  return (
    <main className="page connectivity-page" aria-busy={refreshing}>
      {header}
      {loadError}
      <EmailAccountsPanel />

      <section className="connectivity-section" aria-labelledby="connectivity-services-title">
        <h2 className="connectivity-section-title" id="connectivity-services-title">Services externes</h2>
        {!data && !error && <p className="muted" role="status">Chargement des services…</p>}
        {data && !webCard && <p className="muted">Aucun service externe n’est disponible.</p>}
        {webCard && web && <Disclosure className="connectivity-web" title={webCard.name} icon={<IconSearch size={18} />}
          summary={<>
            <p>Recherche d’informations récentes sur Internet, utilisée par l’assistant selon les réglages de l’administrateur.</p>
            {webError && <p className="connector-error">{webError}</p>}
          </>}
          status={<span className={`email-pill tone-${web.tone}`}>{web.label}</span>}
          labels={{ open: 'Configurer', close: 'Réduire' }} canToggle={user?.role === 'DIRECTOR'}>
          <WebSearchPanel embedded />
        </Disclosure>}
      </section>

      {user?.role === 'DIRECTOR' && data && <section className="connectivity-section" aria-label="Historique">
        <Disclosure className="connector-history" title="Historique des exécutions et erreurs"
          summary={<p>{data.history.length} entrée(s) récentes · actions des connecteurs, sans contenu d’email ni secret.</p>}>
          <div className="connector-history-toolbar">
            <button className="btn btn-sm" type="button" disabled={refreshing} onClick={() => void refresh()}>Actualiser</button>
          </div>
          {data.history.length ? <div className="table-wrap connector-history-wrap"><table className="data-table connector-history-table">
            <caption className="sr-only">Historique des actions de connectivité</caption>
            <thead><tr><th scope="col">Date</th><th scope="col">Utilisateur</th><th scope="col">Connecteur</th><th scope="col">Action</th>
              <th scope="col">État</th><th scope="col">Erreur</th><th scope="col">Référence</th></tr></thead>
            <tbody>{data.history.map((entry) => {
              const status = historyStatus(entry.status)
              const retired = isRetiredSharedConnectorEntry(entry)
              return <tr key={entry.correlation_id} className={retired ? 'is-retired' : undefined}>
                <td className="nowrap">{entry.at ? new Date(entry.at).toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' }) : '—'}</td>
                <td>{entry.user ?? '—'}</td>
                <td>{retired
                  ? <span className="connector-history-retired">Ancien connecteur email partagé <span className="email-pill tone-neutral"
                      title="Ancien connecteur partagé retiré : entrée conservée pour l’historique uniquement">Historique · retiré</span></span>
                  : entry.connector ?? '—'}</td>
                <td><code className="connector-history-action">{entry.action}</code></td>
                <td><span className={`connectivity-history-status status-${entry.status.toLowerCase()}`}>
                  <span aria-hidden="true">{status.icon}</span> {status.label}</span></td>
                <td>{entry.error ?? '—'}</td>
                <td><code>{entry.correlation_id.slice(0, 8)}</code></td>
              </tr>
            })}</tbody></table></div>
            : <p className="muted">Aucune exécution journalisée.</p>}
        </Disclosure>
      </section>}
    </main>
  )
}
