import { useEffect, useState } from 'react'
import { adminEmailAccounts, adminEmailAudit, adminGrantEmailAccess, adminListUsers, adminPolicyMatrix, adminRevokeEmailAccess, adminRetryEmailSuspension, setOrganizationManagedEmailAccount, type AdminEmailAccount, type EmailPermissionName } from '../api/endpoints'
import { ConfidentialityBadge, RoleBadge } from '../components/Badges'
import { IconShield } from '../components/Icons'
import { toolLabel } from '../lib/tools'
import type { PolicyMatrix } from '../types'

export function PermissionsPage() {
  const [policy, setPolicy] = useState<PolicyMatrix>({})
  const [loading, setLoading] = useState(true)
  const [emailAccounts, setEmailAccounts] = useState<AdminEmailAccount[]>([])
  const [emailPermissions, setEmailPermissions] = useState<EmailPermissionName[]>([])
  const [users, setUsers] = useState<Array<{id:string;full_name:string;username:string;role:string;is_active:boolean}>>([])
  const [emailAudit, setEmailAudit] = useState<Array<{id:string;created_at:string;username:string;action:string;resource_id:string}>>([])
  const [selectedEmail, setSelectedEmail] = useState('')
  const [principalType, setPrincipalType] = useState<'role'|'user'>('role')
  const [principal, setPrincipal] = useState('HR')
  const [selectedPermissions, setSelectedPermissions] = useState<EmailPermissionName[]>(['email.account.list','email.search','email.read','email.summarize'])
  const [emailError, setEmailError] = useState('')
  const [managedReason, setManagedReason] = useState('')
  const [managedConfirmation, setManagedConfirmation] = useState('')
  const [managedMethod, setManagedMethod] = useState<'verified_domain'|'director_attestation'>('verified_domain')

  useEffect(() => {
    // Each part loads on its own: the role matrix still shows when the email
    // administration is unavailable, and the reverse.
    Promise.allSettled([adminPolicyMatrix(), adminEmailAccounts(), adminListUsers(), adminEmailAudit()])
      .then(([p, a, u, h]) => {
        if (p.status === 'fulfilled') setPolicy(p.value)
        if (a.status === 'fulfilled') { setEmailAccounts(a.value.accounts); setEmailPermissions(a.value.permissions) }
        else setEmailError("L'administration des comptes email est indisponible pour le moment.")
        if (u.status === 'fulfilled') setUsers(u.value)
        if (h.status === 'fulfilled') setEmailAudit(h.value.events)
      })
      .finally(() => setLoading(false))
  }, [])

  if (loading) {
    return (
      <div className="centered-spinner">
        <div className="spinner" />
      </div>
    )
  }

  const roles = Object.keys(policy)
  const departments = Array.from(new Set(roles.flatMap((r) => policy[r].departments))).sort()
  const selectedAccount = emailAccounts.find((a) => a.id === selectedEmail)
  const refreshEmail = async () => {
    const [a, h] = await Promise.all([adminEmailAccounts(), adminEmailAudit()]); setEmailAccounts(a.accounts); setEmailAudit(h.events)
  }
  const grantEmail = async () => {
    if (!selectedEmail) return
    try { await adminGrantEmailAccess(selectedEmail, { principal_type: principalType, principal, permissions: selectedPermissions }); setEmailError(''); await refreshEmail() }
    catch (e) { setEmailError(e instanceof Error ? e.message : 'Impossible d’accorder cet accès.') }
  }

  return (
    <div className="page">
      <div className="page-header">
        <h1>Permissions</h1>
        <p>
          La matrice RBAC/ABAC réellement appliquée par le backend à chaque requête — pas une documentation à
          part, ce sont les règles exactes évaluées par <code className="mono">app/policy/rules.py</code>. Un
          Directeur peut en plus accorder des accès ponctuels par employé depuis la page Utilisateurs.
        </p>
      </div>

      <section className="card card-pad" style={{ marginTop: 28 }} aria-labelledby="email-permissions-title">
        <h2 id="email-permissions-title">Accès aux comptes email</h2>
        <p>Chaque droit porte sur un compte précis. Les comptes personnels exigent le consentement explicite du propriétaire; les comptes administrés peuvent être partagés selon la politique de l’organisation.</p>
        {emailError && <div className="error-banner" role="alert">{emailError}</div>}
        {emailAccounts.length === 0 ? <p>Aucun compte connecté à administrer.</p> : <>
          <label>Compte individuel<select className="input" value={selectedEmail} onChange={(e) => setSelectedEmail(e.target.value)}>
            <option value="">Choisir un compte…</option>{emailAccounts.map((a) => <option key={a.id} value={a.id}>{a.email_address} · {a.provider} · {a.owner_name}</option>)}
          </select></label>
          {selectedAccount && <>
            <p><strong>{selectedAccount.email_address}</strong> · propriétaire : {selectedAccount.owner_name} · {selectedAccount.organization_managed ? 'administré par l’organisation' : selectedAccount.organization_managed_unconfirmed_legacy ? 'ancienne désignation non vérifiée : consentement du propriétaire requis' : selectedAccount.owner_consent ? 'consentement de partage donné' : 'privé : consentement requis'}</p>
            {selectedAccount.organization_managed ? <>
              <p>Confirmation : {selectedAccount.organization_managed_confirmation_method} · {selectedAccount.organization_managed_confirmation_reason}</p>
              <button className="btn" type="button" onClick={async()=>{try { await setOrganizationManagedEmailAccount(selectedEmail,false); await refreshEmail() } catch(e) { setEmailError(e instanceof Error ? e.message : 'Échec de la modification.') }}}>Retirer le statut administré</button>
            </> : <div className="card card-pad" style={{margin:'12px 0'}}>
              <p>La désignation exige une vérification explicite. Pour IMAP sans preuve de domaine, l’action enregistre une attestation du directeur.</p>
              <label>Méthode<select className="input" value={managedMethod} onChange={e=>setManagedMethod(e.target.value as typeof managedMethod)}><option value="verified_domain">Domaine d’organisation vérifié</option>{selectedAccount.provider==='imap' && <option value="director_attestation">Attestation du directeur (IMAP)</option>}</select></label>
              <label>Motif<input className="input" value={managedReason} onChange={e=>setManagedReason(e.target.value)} placeholder="Comment le contrôle par l’organisation a-t-il été établi ?" /></label>
              <label>Saisissez <code>I CONFIRM THIS MAILBOX IS ORGANIZATION CONTROLLED</code><input className="input" value={managedConfirmation} onChange={e=>setManagedConfirmation(e.target.value)} /></label>
              <button className="btn" type="button" disabled={managedReason.trim().length<12 || managedConfirmation !== 'I CONFIRM THIS MAILBOX IS ORGANIZATION CONTROLLED'} onClick={async()=>{try { await setOrganizationManagedEmailAccount(selectedEmail,true,managedReason,managedMethod,managedConfirmation); setManagedReason(''); setManagedConfirmation(''); await refreshEmail() } catch(e) { setEmailError(e instanceof Error ? e.message : 'Échec de la modification.') }}}>Confirmer le statut administré</button>
            </div>}
            <div style={{display:'flex',gap:10,flexWrap:'wrap',margin:'12px 0'}}>
              <select className="input" value={principalType} onChange={(e) => { const t=e.target.value as 'role'|'user'; setPrincipalType(t); setPrincipal(t==='role'?'HR':(users[0]?.id??'')) }}>
                <option value="role">Rôle</option><option value="user">Utilisateur</option>
              </select>
              {principalType==='role' ? <select className="input" value={principal} onChange={(e)=>setPrincipal(e.target.value)}>{roles.map((r)=><option key={r}>{r}</option>)}</select>
                : <select className="input" value={principal} onChange={(e)=>setPrincipal(e.target.value)}>{users.filter((u)=>u.is_active).map((u)=><option key={u.id} value={u.id}>{u.full_name} ({u.role})</option>)}</select>}
            </div>
            <div style={{display:'flex',gap:16,flexWrap:'wrap',marginBottom:12}}>{emailPermissions.map((p)=><label key={p}><input type="checkbox" checked={selectedPermissions.includes(p)} onChange={(e)=>setSelectedPermissions(e.target.checked?[...selectedPermissions,p]:selectedPermissions.filter((x)=>x!==p))}/> {p}</label>)}</div>
            <button className="btn btn-primary" type="button" disabled={!selectedPermissions.length || !principal} onClick={()=>void grantEmail()}>Accorder ces droits sur ce compte</button>
            <h3>Accès effectifs accordés</h3>
            {selectedAccount.pending_suspensions?.length > 0 && <div className="error-banner" role="alert">
              <strong>Accès délégué suspendu — finalisation requise.</strong>
              <p>La suspension reste active jusqu’à la réconciliation avec l’audit et les droits. Ne la retirez pas manuellement.</p>
              <ul>{selectedAccount.pending_suspensions.map((s) => <li key={s.id}>
                {s.operation === 'GRANT_REVOKE' ? `Révocation de ${s.principal_type} ${s.principal}` : s.operation === 'OWNER_CONSENT_REVOKE' ? 'Retrait du consentement du propriétaire' : 'Retrait du statut administré'}
                {' · '}{s.created_at ? new Date(s.created_at).toLocaleString() : 'date inconnue'}{' '}
                <button className="btn btn-secondary" type="button" onClick={async()=>{try { await adminRetryEmailSuspension(selectedEmail,s.id); setEmailError(''); await refreshEmail() } catch(e) { setEmailError(e instanceof Error ? e.message : 'Suspension conservée ; reprise requise.') }}}>Reprendre et réconcilier</button>
              </li>)}</ul>
            </div>}
            {selectedAccount.grants.length===0 ? <p>Aucun accès délégué.</p> : <ul>{selectedAccount.grants.map((g)=><li key={g.id}>{g.principal_type==='role'?'Rôle':'Utilisateur'} {g.principal} · {g.permissions.join(', ')} <button className="btn btn-secondary" type="button" onClick={async()=>{try { await adminRevokeEmailAccess(selectedEmail,g.id); setEmailError(''); await refreshEmail() } catch(e) { setEmailError(e instanceof Error ? e.message : 'Révocation non confirmée ; les droits précédents peuvent rester actifs.'); await refreshEmail().catch(()=>{}) }}}>Révoquer</button></li>)}</ul>}
          </>}
        </>}
        <h3>Historique récent</h3><ul>{emailAudit.slice(0,20).map((e)=><li key={e.id}>{new Date(e.created_at).toLocaleString()} · {e.username} · {e.action} · compte {emailAccounts.find((a)=>a.id===e.resource_id)?.email_address??'indisponible'}</li>)}</ul>
      </section>

      <div className="card" style={{ marginBottom: 24 }}>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Rôle</th>
                {departments.map((d) => (
                  <th key={d} style={{ textAlign: 'center' }}>
                    {d}
                  </th>
                ))}
                <th>Niveau max.</th>
              </tr>
            </thead>
            <tbody>
              {roles.map((role) => (
                <tr key={role}>
                  <td>
                    <RoleBadge role={role} />
                  </td>
                  {departments.map((d) => (
                    <td key={d} style={{ textAlign: 'center' }}>
                      {policy[role].departments.includes(d) ? (
                        <span style={{ color: 'var(--allow)', fontWeight: 700 }}>✓</span>
                      ) : (
                        <span style={{ color: 'var(--border-strong)' }}>—</span>
                      )}
                    </td>
                  ))}
                  <td>
                    <ConfidentialityBadge level={policy[role].max_level} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <h3 style={{ marginBottom: 10 }}>Outils MCP par rôle</h3>
      <p style={{ color: 'var(--text-muted)', fontSize: 13, marginBottom: 14, maxWidth: '70ch' }}>
        Un outil absent de cette liste n'est même pas proposé à l'assistant IA pour ce rôle — il n'y a rien à
        refuser, l'option n'existe pas dans sa session.
      </p>
      <div className="tool-grid">
        {roles.map((role) => (
          <div key={role} className="card card-pad tool-role-card">
            <RoleBadge role={role} />
            <div className="tool-pill-list">
              {policy[role].tools.map((t) => (
                <span key={t} className="tool-pill">
                  {toolLabel(t)}
                </span>
              ))}
              {policy[role].tools.length === 0 && (
                <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>Aucun outil</span>
              )}
            </div>
          </div>
        ))}
      </div>

      <div className="card card-pad" style={{ marginTop: 24, display: 'flex', gap: 12, alignItems: 'flex-start' }}>
        <IconShield size={20} style={{ color: 'var(--accent)', flexShrink: 0, marginTop: 2 }} />
        <p style={{ margin: 0, fontSize: 13, color: 'var(--text-muted)' }}>
          Ces règles sont vérifiées indépendamment à trois niveaux — l'API documents, le retrieval RAG et chaque
          outil du serveur MCP — pour qu'une faille dans une couche ne devienne pas un contournement complet
          (défense en profondeur).
        </p>
      </div>
    </div>
  )
}
