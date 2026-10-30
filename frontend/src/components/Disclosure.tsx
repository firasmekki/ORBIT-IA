import { useId, useState, type ReactNode } from 'react'
import { SHOW_HIDE, disclosureToggle, type DisclosureLabels } from '../lib/disclosure'

/** One heading, one status, one toggle: a section whose body is shown (and
 * mounted) only when opened - its content never appears twice. The toggle is
 * a real button (aria-expanded / aria-controls) whose text is the action it
 * performs. `canToggle=false` keeps only the header (e.g. a status for a role
 * that cannot configure). */
export function Disclosure({
  title, summary, status, icon, labels = SHOW_HIDE, defaultOpen = false, canToggle = true, variant = 'card',
  headingLevel = 2, className = '', children,
}: {
  title: string
  summary?: ReactNode
  status?: ReactNode
  /** Optional decorative icon before the heading. */
  icon?: ReactNode
  labels?: DisclosureLabels
  defaultOpen?: boolean
  canToggle?: boolean
  variant?: 'card' | 'inline'
  headingLevel?: 2 | 3
  className?: string
  children?: ReactNode
}) {
  const [open, setOpen] = useState(defaultOpen)
  const panelId = `disclosure-${useId().replace(/:/g, '')}`
  const toggle = disclosureToggle(open, labels, panelId)
  const Heading = headingLevel === 2 ? 'h2' : 'h3'
  return (
    <section className={`disclosure disclosure-${variant}${variant === 'card' ? ' card' : ''}${open ? ' is-open' : ''} ${className}`.trim()}
      aria-labelledby={`${panelId}-title`}>
      <div className="disclosure-head">
        {icon && <span className="disclosure-icon" aria-hidden="true">{icon}</span>}
        <div className="disclosure-heading">
          <Heading id={`${panelId}-title`}>{title}</Heading>
          {summary && <div className="disclosure-summary">{summary}</div>}
        </div>
        <div className="disclosure-side">
          {status}
          {canToggle && (
            <button type="button" className="btn disclosure-toggle" aria-expanded={toggle['aria-expanded']}
              aria-controls={toggle['aria-controls']} onClick={() => setOpen((v) => !v)}>
              <span className="disclosure-chevron" aria-hidden="true" />
              {toggle.label}
            </button>
          )}
        </div>
      </div>
      {canToggle && <div id={panelId} className="disclosure-panel" role="region" aria-labelledby={`${panelId}-title`} hidden={!open}>
        {open && children}
      </div>}
    </section>
  )
}
