// Open/closed sections of the Connectivity page (components/Disclosure.tsx).
// Pure, tested in tests/emailAccounts.test.mjs: the toggle always says the
// action it will perform, and exposes its state to assistive technologies.

export interface DisclosureLabels {
  /** Shown while closed: what clicking will do ("Afficher", "Configurer"). */
  open: string
  /** Shown while open ("Masquer", "Réduire"). */
  close: string
}

export const SHOW_HIDE: DisclosureLabels = { open: 'Afficher', close: 'Masquer' }

export function disclosureToggle(isOpen: boolean, labels: DisclosureLabels, panelId: string) {
  return {
    label: isOpen ? labels.close : labels.open,
    'aria-expanded': isOpen,
    'aria-controls': panelId,
  }
}
