// ----------------------------------------------------------------------------
// Live API client for the Datacrawlr backend.
//
// Endpoints live under `${NEXT_PUBLIC_API_BASE_URL}/v1`. Responses use camelCase
// aliases (set in the FastAPI schemas), so the wire shape lines up with the TS
// types in `./types.ts` and we can hand the parsed JSON straight to the UI.
//
// Caching strategy:
//   * Server-side fetches opt into Next.js's data cache via `next.revalidate`
//     so popular pages can be served from the cache while still picking up
//     fresh data within the revalidation window.
//   * Each function is wrapped with React's `cache()` so multiple awaits of
//     the same path within a single server render dedupe to one HTTP call
//     (e.g. the search page's synthesis + results panes both reading the
//     same query).
//
// On 404 we return `null` so callers can fall through to `notFound()`; every
// other non-2xx throws so the route's error boundary catches it.
// ----------------------------------------------------------------------------

import { cache } from "react"

import type {
  Dataset,
  GraphEdge,
  GraphNode,
  SearchFilters,
  SearchResult,
} from "./types"

const BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000"
const API_BASE = `${BASE_URL}/v1`

// Freshness windows per endpoint type, tuned to how often the underlying
// data actually changes. Short for query-driven things (search, related),
// long for site-wide counters.
const REVALIDATE = {
  search: 60,
  trending: 300,
  recent: 60,
  graph: 120,
  dataset: 60,
  related: 60,
  list: 300,
  stats: 600,
} as const

export interface PublicStats {
  totalDatasets: number
  totalSources: number
  totalRelationships: number
  lastUpdatedAt: string | null
}

async function apiFetch<T>(
  path: string,
  revalidate: number,
  init?: RequestInit
): Promise<T | null> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    next: { revalidate },
  })
  if (!res.ok) {
    if (res.status === 404) return null
    const body = await res.text().catch(() => "")
    throw new Error(`API ${res.status} ${path}: ${body}`)
  }
  return (await res.json()) as T
}

export const searchDatasets = cache(
  async (q: string, filters?: SearchFilters): Promise<SearchResult[]> => {
    const params = new URLSearchParams({ q })
    filters?.modality?.forEach((m) => params.append("modality", m))
    filters?.license?.forEach((l) => params.append("license_type", l))
    filters?.source?.forEach((s) => params.append("source", s))
    if (filters?.minSize !== undefined)
      params.set("minSize", String(filters.minSize))
    if (filters?.maxSize !== undefined)
      params.set("maxSize", String(filters.maxSize))
    if (filters?.minQuality !== undefined)
      params.set("minQuality", String(filters.minQuality))
    if (filters?.updatedWithin)
      params.set("updatedWithin", filters.updatedWithin)

    const data = await apiFetch<{
      results: SearchResult[]
      total: number
    }>(`/search/?${params}`, REVALIDATE.search)
    return data?.results ?? []
  }
)

export const getDatasetBySlug = cache(
  async (slug: string): Promise<Dataset | null> => {
    return apiFetch<Dataset>(
      `/datasets/${encodeURIComponent(slug)}`,
      REVALIDATE.dataset
    )
  }
)

export const getRelatedDatasets = cache(
  async (slug: string, limit = 10): Promise<Dataset[]> => {
    const data = await apiFetch<{ items: Dataset[]; total: number }>(
      `/datasets/${encodeURIComponent(slug)}/related?limit=${limit}`,
      REVALIDATE.related
    )
    return data?.items ?? []
  }
)

export const getGraph = cache(
  async (
    focusSlug?: string,
    maxNodes = 150
  ): Promise<{ nodes: GraphNode[]; edges: GraphEdge[] }> => {
    const params = new URLSearchParams()
    if (focusSlug) params.set("focus", focusSlug)
    params.set("maxNodes", String(maxNodes))
    const data = await apiFetch<{ nodes: GraphNode[]; edges: GraphEdge[] }>(
      `/graph/?${params}`,
      REVALIDATE.graph
    )
    return data ?? { nodes: [], edges: [] }
  }
)

export const getTrendingDatasets = cache(
  async (limit = 8): Promise<Dataset[]> => {
    const data = await apiFetch<{ items: Dataset[]; total: number }>(
      `/search/trending?limit=${limit}`,
      REVALIDATE.trending
    )
    return data?.items ?? []
  }
)

export const getRecentlyUpdated = cache(async (limit = 6): Promise<Dataset[]> => {
  const data = await apiFetch<{ items: Dataset[]; total: number }>(
    `/search/recent?limit=${limit}`,
    REVALIDATE.recent
  )
  return data?.items ?? []
})

export const getDatasets = cache(async (limit = 100): Promise<Dataset[]> => {
  const data = await apiFetch<{ items: Dataset[]; total: number }>(
    `/datasets/?limit=${limit}&sort=popular`,
    REVALIDATE.list
  )
  return data?.items ?? []
})

export const getStats = cache(async (): Promise<PublicStats | null> => {
  return apiFetch<PublicStats>(`/stats`, REVALIDATE.stats)
})
