// Light / dark / system theme. The resolved theme is written on <html
// data-theme>, which the stylesheet reads; index.html applies the stored
// choice before React starts, so there is no flash of the wrong theme.

export type ThemeChoice = 'light' | 'dark' | 'system'
export const THEME_KEY = 'orbitia_theme'

export function readThemeChoice(raw: string | null): ThemeChoice {
  return raw === 'light' || raw === 'dark' ? raw : 'system'
}

export function resolveTheme(choice: ThemeChoice, prefersDark: boolean): 'light' | 'dark' {
  return choice === 'system' ? (prefersDark ? 'dark' : 'light') : choice
}

function prefersDark(): boolean {
  return typeof window !== 'undefined' && window.matchMedia?.('(prefers-color-scheme: dark)').matches === true
}

export function storedThemeChoice(): ThemeChoice {
  try {
    return readThemeChoice(localStorage.getItem(THEME_KEY))
  } catch {
    return 'system'
  }
}

/** Apply and remember a choice; "system" follows the OS while it stays selected. */
export function applyTheme(choice: ThemeChoice): void {
  try {
    if (choice === 'system') localStorage.removeItem(THEME_KEY)
    else localStorage.setItem(THEME_KEY, choice)
  } catch {
    // the choice still applies to this page
  }
  document.documentElement.dataset.theme = resolveTheme(choice, prefersDark())
}

/** Keep "system" in sync with the OS setting; returns the unsubscribe. */
export function followSystemTheme(): () => void {
  const media = window.matchMedia?.('(prefers-color-scheme: dark)')
  if (!media) return () => {}
  const onChange = () => {
    if (storedThemeChoice() === 'system') applyTheme('system')
  }
  media.addEventListener('change', onChange)
  return () => media.removeEventListener('change', onChange)
}
