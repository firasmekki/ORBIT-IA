// The sidebar of ORBIT AI: three groups, what each role sees, and the title
// of every page (breadcrumb). Kept apart from AppLayout so it can be tested.
// Visibility here is convenience only: every route and API still checks the
// role on the server (RequireRole, backend RBAC/ABAC).

export type IconName =
  | 'dashboard'
  | 'document'
  | 'plug'
  | 'chat'
  | 'agent'
  | 'users'
  | 'shield'
  | 'bell'
  | 'audit'
  | 'settings'

export interface NavItemDef {
  to: string
  label: string
  icon: IconName
}

export interface NavGroupDef {
  id: 'workspace' | 'assistance' | 'direction'
  label: string
  /** The AI group is set apart (accent label) without taking more room. */
  accent?: boolean
  items: NavItemDef[]
}

const SETTINGS: NavItemDef = { to: '/settings', label: 'Paramètres', icon: 'settings' }

const WORKSPACE: NavItemDef[] = [
  { to: '/', label: 'Tableau de bord', icon: 'dashboard' },
  { to: '/documents', label: 'Documents', icon: 'document' },
  { to: '/connectivity', label: 'Connectivité', icon: 'plug' },
]

const ASSISTANCE: NavItemDef[] = [
  { to: '/chat', label: 'Assistant IA', icon: 'chat' },
  { to: '/agent', label: 'Mon Agent', icon: 'agent' },
]

const DIRECTION: NavItemDef[] = [
  { to: '/admin', label: 'Utilisateurs', icon: 'users' },
  { to: '/permissions', label: 'Permissions', icon: 'shield' },
  { to: '/alerts', label: 'Alertes', icon: 'bell' },
  { to: '/audit', label: "Journal d'audit", icon: 'audit' },
  SETTINGS,
]

/** The groups a role sees. Every page appears once: a non-director, who has
 * no Direction group, finds Paramètres at the end of the workspace group. */
export function navigationFor(role: string): NavGroupDef[] {
  const director = role === 'DIRECTOR'
  const groups: NavGroupDef[] = [
    { id: 'workspace', label: 'Espace de travail', items: director ? WORKSPACE : [...WORKSPACE, SETTINGS] },
    { id: 'assistance', label: 'Assistance intelligente', accent: true, items: ASSISTANCE },
  ]
  if (director) groups.push({ id: 'direction', label: 'Direction', items: DIRECTION })
  return groups
}

const EXTRA_TITLES: Record<string, [string, string]> = {
  '/profile': ['Compte', 'Mon profil'],
}

/** [group, page] for the breadcrumb; unknown paths fall back to the product name. */
export function pageTitle(pathname: string, role = 'DIRECTOR'): [string, string] {
  for (const group of navigationFor(role)) {
    const item = group.items.find((i) => i.to === pathname)
    if (item) return [group.label, item.label]
  }
  return EXTRA_TITLES[pathname] ?? ['ORBIT AI', '']
}

/** The group holding the current page - always shown open. */
export function activeGroup(pathname: string, role: string): NavGroupDef['id'] | null {
  return navigationFor(role).find((g) => g.items.some((i) => i.to === pathname))?.id ?? null
}

export const NAV_COLLAPSED_GROUPS_KEY = 'orbitia_nav_closed_groups'

export function parseClosedGroups(raw: string | null): Set<string> {
  try {
    const value = JSON.parse(raw ?? '[]')
    return new Set(Array.isArray(value) ? value.filter((v) => typeof v === 'string') : [])
  } catch {
    return new Set()
  }
}
