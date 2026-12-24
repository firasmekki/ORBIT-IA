// Dashboard figures computed from data the page already loads.

const DAY_MS = 86_400_000

/** Conversations started per day over the last `days` days (oldest first). */
export function dailyActivity(conversations: { created_at: string }[], now = new Date(), days = 14) {
  const end = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime() + DAY_MS
  const buckets = Array.from({ length: days }, (_, i) => {
    const day = new Date(end - (days - i) * DAY_MS)
    return { day: day.toLocaleDateString('fr-FR', { day: '2-digit', month: '2-digit' }), count: 0, start: day.getTime() }
  })
  for (const c of conversations) {
    const index = Math.floor((new Date(c.created_at).getTime() - buckets[0].start) / DAY_MS)
    if (index >= 0 && index < days) buckets[index].count += 1
  }
  return buckets.map(({ day, count }) => ({ day, count }))
}

/** "Aujourd'hui", "Hier", "Il y a 3 jours", then a short date. */
export function relativeDate(iso: string, now = Date.now()): string {
  const days = Math.floor((now - new Date(iso).getTime()) / DAY_MS)
  if (days <= 0) return "Aujourd'hui"
  if (days === 1) return 'Hier'
  if (days < 7) return `Il y a ${days} jours`
  return new Date(iso).toLocaleDateString('fr-FR', { day: 'numeric', month: 'short' })
}
