import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'
import { RoleBadge } from '../components/Badges'
import { NotificationBell } from '../components/NotificationBell'
import {
  IconAgent,
  IconAudit,
  IconBell,
  IconChat,
  IconChevronDown,
  IconDashboard,
  IconDocument,
  IconLogout,
  IconMenu,
  IconMoon,
  IconPlug,
  IconSearch,
  IconSettings,
  IconShield,
  IconSidebar,
  IconSun,
  IconSystem,
  IconUser,
  IconUsers,
} from '../components/Icons'
import {
  NAV_COLLAPSED_GROUPS_KEY,
  activeGroup,
  navigationFor,
  pageTitle,
  parseClosedGroups,
  type IconName,
  type NavItemDef,
} from '../lib/navigation'
import { applyTheme, followSystemTheme, storedThemeChoice, type ThemeChoice } from '../lib/theme'

const SIDEBAR_COLLAPSED_KEY = 'orbitia_sidebar_collapsed'

const ICONS: Record<IconName, typeof IconDashboard> = {
  dashboard: IconDashboard,
  document: IconDocument,
  plug: IconPlug,
  chat: IconChat,
  agent: IconAgent,
  users: IconUsers,
  shield: IconShield,
  bell: IconBell,
  audit: IconAudit,
  settings: IconSettings,
}

const THEMES: { value: ThemeChoice; label: string; icon: typeof IconSun }[] = [
  { value: 'light', label: 'Clair', icon: IconSun },
  { value: 'dark', label: 'Sombre', icon: IconMoon },
  { value: 'system', label: 'Système', icon: IconSystem },
]

function initials(name: string): string {
  return name
    .split(' ')
    .map((p) => p[0])
    .slice(0, 2)
    .join('')
    .toUpperCase()
}

function readStorage(key: string): string | null {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}

function writeStorage(key: string, value: string): void {
  try {
    localStorage.setItem(key, value)
  } catch {
    // a per-browser preference only
  }
}

export function AppLayout() {
  const { user, logout } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [search, setSearch] = useState('')
  const [collapsed, setCollapsed] = useState(() => readStorage(SIDEBAR_COLLAPSED_KEY) === '1')
  const [closedGroups, setClosedGroups] = useState(() => parseClosedGroups(readStorage(NAV_COLLAPSED_GROUPS_KEY)))
  const [theme, setTheme] = useState<ThemeChoice>(storedThemeChoice)
  // The mobile drawer and the profile menu remember the page they were opened
  // on: going to another page closes them, with no extra render.
  const [drawerPath, setDrawerPath] = useState<string | null>(null)
  const [menuPath, setMenuPath] = useState<string | null>(null)
  const mobileOpen = drawerPath === location.pathname
  const menuOpen = menuPath === location.pathname
  const setMobileOpen = (open: boolean) => setDrawerPath(open ? location.pathname : null)
  const setMenuOpen = (open: boolean) => setMenuPath(open ? location.pathname : null)
  const menuRef = useRef<HTMLDivElement>(null)
  const searchRef = useRef<HTMLInputElement>(null)

  useEffect(followSystemTheme, [])

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') {
        setMenuPath(null)
        setDrawerPath(null)
      }
      // "/" focuses the global search, unless the user is already typing.
      const target = e.target as HTMLElement
      const typing = target.closest('input, textarea, select, [contenteditable="true"]')
      if (e.key === '/' && !typing) {
        e.preventDefault()
        searchRef.current?.focus()
      }
    }
    function onClick(e: MouseEvent) {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) setMenuPath(null)
    }
    document.addEventListener('keydown', onKey)
    document.addEventListener('mousedown', onClick)
    return () => {
      document.removeEventListener('keydown', onKey)
      document.removeEventListener('mousedown', onClick)
    }
  }, [])

  if (!user) return null

  const isDirector = user.role === 'DIRECTOR'
  const groups = navigationFor(user.role)
  const current = activeGroup(location.pathname, user.role)
  const [group, title] = pageTitle(location.pathname, user.role)

  function handleLogout() {
    logout()
    navigate('/login')
  }

  function toggleSidebar() {
    setCollapsed((prev) => {
      const next = !prev
      writeStorage(SIDEBAR_COLLAPSED_KEY, next ? '1' : '0')
      return next
    })
  }

  function toggleGroup(id: string) {
    setClosedGroups((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      writeStorage(NAV_COLLAPSED_GROUPS_KEY, JSON.stringify([...next]))
      return next
    })
  }

  function chooseTheme(choice: ThemeChoice) {
    applyTheme(choice)
    setTheme(choice)
  }

  function handleSearch(e: FormEvent) {
    e.preventDefault()
    const q = search.trim()
    navigate(q ? `/documents?q=${encodeURIComponent(q)}` : '/documents')
  }

  function renderItem(item: NavItemDef) {
    const Icon = ICONS[item.icon]
    return (
      <NavLink
        key={item.to}
        to={item.to}
        end={item.to === '/'}
        data-tooltip={collapsed ? item.label : undefined}
        aria-label={item.label}
        className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`}
      >
        <span className="nav-icon">
          <Icon size={18} />
        </span>
        <span className="nav-link-label">{item.label}</span>
      </NavLink>
    )
  }

  return (
    <div className="app-shell">
      {mobileOpen && <div className="sidebar-backdrop" onClick={() => setMobileOpen(false)} />}
      <aside
        className={`sidebar${collapsed ? ' collapsed' : ''}${mobileOpen ? ' mobile-open' : ''}`}
        aria-label="Navigation principale"
      >
        <Link to="/" className="brand" aria-label="ORBIT AI — tableau de bord">
          <img className="brand-mark" src="/logo-orbit-mark.png" alt="" aria-hidden="true" />
          <span className="brand-wordmark">
            ORBIT <span>AI</span>
          </span>
        </Link>

        <div className="sidebar-nav">
          {groups.map((g) => {
            // The group of the current page always stays open.
            const open = !closedGroups.has(g.id) || current === g.id
            return (
              <nav key={g.id} className={`nav-group${g.accent ? ' nav-group-accent' : ''}`} aria-label={g.label}>
                <button
                  type="button"
                  className="nav-label"
                  aria-expanded={open}
                  aria-controls={`nav-group-${g.id}`}
                  onClick={() => toggleGroup(g.id)}
                  disabled={current === g.id}
                  title={current === g.id ? undefined : open ? 'Replier' : 'Déplier'}
                >
                  <span>{g.label}</span>
                  <IconChevronDown size={13} className="nav-label-chevron" />
                </button>
                {open && (
                  <div id={`nav-group-${g.id}`} className="nav-group-items">
                    {g.items.map(renderItem)}
                  </div>
                )}
              </nav>
            )
          })}
        </div>

        <div className="sidebar-footer">
          <button
            type="button"
            className="sidebar-collapse"
            onClick={toggleSidebar}
            aria-label={collapsed ? 'Déplier le menu' : 'Réduire le menu'}
            data-tooltip={collapsed ? 'Déplier le menu' : undefined}
          >
            <IconSidebar size={18} />
            <span className="nav-link-label">Réduire le menu</span>
          </button>
          <Link to="/profile" className="user-chip" data-tooltip={collapsed ? user.full_name : undefined}>
            <div className="avatar">{initials(user.full_name)}</div>
            <div className="user-chip-text">
              <div className="user-chip-name">{user.full_name}</div>
              <div className="user-chip-role">
                <RoleBadge role={user.role} />
              </div>
            </div>
          </Link>
        </div>
      </aside>

      <div className="main">
        <header className="topbar">
          <button
            className="icon-btn mobile-only"
            type="button"
            aria-label="Ouvrir le menu"
            onClick={() => setMobileOpen(true)}
          >
            <IconMenu size={18} />
          </button>
          <div className="topbar-heading">
            <nav className="breadcrumb" aria-label="Fil d'Ariane">
              <span className="breadcrumb-parent">{group}</span>
              <span className="breadcrumb-sep">/</span>
              <span className="breadcrumb-current" aria-current="page">
                {title}
              </span>
            </nav>
          </div>
          <form className="topbar-search" onSubmit={handleSearch} role="search">
            <IconSearch size={15} />
            <input
              ref={searchRef}
              placeholder="Rechercher un document…"
              aria-label="Rechercher un document"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            <span className="kbd" aria-hidden="true">
              /
            </span>
          </form>
          <div className="topbar-actions">
            {isDirector && <NotificationBell />}
            <div className="profile-menu-wrap" ref={menuRef}>
              <button
                type="button"
                className="topbar-user"
                aria-haspopup="menu"
                aria-expanded={menuOpen}
                aria-label="Menu du profil"
                onClick={() => setMenuOpen(!menuOpen)}
              >
                <div className="avatar avatar-sm">{initials(user.full_name)}</div>
                <span className="topbar-user-name">{user.full_name.split(' ')[0]}</span>
                <IconChevronDown size={14} />
              </button>
              {menuOpen && (
                <div className="menu profile-menu" role="menu">
                  <div className="menu-header">
                    <div className="user-chip-name">{user.full_name}</div>
                    <div className="user-chip-role" style={{ marginTop: 2 }}>
                      {user.email}
                    </div>
                    <div style={{ marginTop: 8 }}>
                      <RoleBadge role={user.role} />
                    </div>
                  </div>
                  <Link to="/profile" className="menu-item" role="menuitem">
                    <IconUser size={16} /> Mon profil
                  </Link>
                  <Link to="/agent" className="menu-item" role="menuitem">
                    <IconAgent size={16} /> Mon Agent
                  </Link>
                  <Link to="/settings" className="menu-item" role="menuitem">
                    <IconSettings size={16} /> Paramètres
                  </Link>
                  <div className="menu-sep" />
                  <div className="menu-theme" role="group" aria-label="Thème">
                    {THEMES.map((t) => (
                      <button
                        key={t.value}
                        type="button"
                        role="menuitemradio"
                        aria-checked={theme === t.value}
                        className={`menu-theme-option${theme === t.value ? ' is-active' : ''}`}
                        onClick={() => chooseTheme(t.value)}
                      >
                        <t.icon size={15} />
                        {t.label}
                      </button>
                    ))}
                  </div>
                  <div className="menu-sep" />
                  <button type="button" className="menu-item menu-item-danger" role="menuitem" onClick={handleLogout}>
                    <IconLogout size={16} /> Se déconnecter
                  </button>
                </div>
              )}
            </div>
          </div>
        </header>
        <Outlet />
      </div>
    </div>
  )
}
