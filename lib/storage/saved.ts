const SAVED_KEY = "datacrawlr:saved"

export function getSavedSlugs(): string[] {
  if (typeof window === "undefined") return []
  try {
    const raw = window.localStorage.getItem(SAVED_KEY)
    if (!raw) return []
    const parsed: unknown = JSON.parse(raw)
    if (!Array.isArray(parsed)) return []
    return parsed.filter((x): x is string => typeof x === "string")
  } catch {
    return []
  }
}

export function isSlugSaved(slug: string): boolean {
  return getSavedSlugs().includes(slug)
}

export function toggleSavedSlug(slug: string): boolean {
  if (typeof window === "undefined") return false
  const current = getSavedSlugs()
  const isSaved = current.includes(slug)
  const next = isSaved ? current.filter((s) => s !== slug) : [...current, slug]
  try {
    window.localStorage.setItem(SAVED_KEY, JSON.stringify(next))
  } catch {
    // localStorage may be disabled — silently no-op
  }
  return !isSaved
}
