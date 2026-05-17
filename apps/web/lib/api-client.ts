// ----------------------------------------------------------------------------
// Live API client for the Datacrawlr backend.
//
// Endpoints live under `${NEXT_PUBLIC_API_BASE_URL}/v1`. Responses use camelCase
// aliases (set in the FastAPI schemas), so the wire shape lines up with the TS
// types in `./types.ts` and we can hand the parsed JSON straight to the UI.
//
// On 404 we return `null` so callers can fall through to `notFound()`; every
// other non-2xx throws so the route's error boundary catches it.
// ----------------------------------------------------------------------------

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

export interface PublicStats {
  totalDatasets: number
  totalSources: number
  totalRelationships: number
  lastUpdatedAt: string | null
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T | null> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    cache: "no-store",
  })
  if (!res.ok) {
    if (res.status === 404) return null
    const body = await res.text().catch(() => "")
    throw new Error(`API ${res.status} ${path}: ${body}`)
  }
  return (await res.json()) as T
}

export async function searchDatasets(
  q: string,
  filters?: SearchFilters
): Promise<SearchResult[]> {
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
  }>(`/search/?${params}`)
  return data?.results ?? []
}

export async function getDatasetBySlug(slug: string): Promise<Dataset | null> {
  return apiFetch<Dataset>(`/datasets/${encodeURIComponent(slug)}`)
}

export async function getRelatedDatasets(
  slug: string,
  limit = 10
): Promise<Dataset[]> {
  const data = await apiFetch<{ items: Dataset[]; total: number }>(
    `/datasets/${encodeURIComponent(slug)}/related?limit=${limit}`
  )
  return data?.items ?? []
}

export async function getGraph(
  focusSlug?: string,
  maxNodes = 150
): Promise<{ nodes: GraphNode[]; edges: GraphEdge[] }> {
  const params = new URLSearchParams()
  if (focusSlug) params.set("focus", focusSlug)
  params.set("maxNodes", String(maxNodes))
  const data = await apiFetch<{ nodes: GraphNode[]; edges: GraphEdge[] }>(
    `/graph/?${params}`
  )
  return data ?? { nodes: [], edges: [] }
}

export async function getTrendingDatasets(limit = 8): Promise<Dataset[]> {
  const data = await apiFetch<{ items: Dataset[]; total: number }>(
    `/search/trending?limit=${limit}`
  )
  return data?.items ?? []
}

export async function getRecentlyUpdated(limit = 6): Promise<Dataset[]> {
  const data = await apiFetch<{ items: Dataset[]; total: number }>(
    `/search/recent?limit=${limit}`
  )
  return data?.items ?? []
}

export async function getDatasets(limit = 100): Promise<Dataset[]> {
  const data = await apiFetch<{ items: Dataset[]; total: number }>(
    `/datasets/?limit=${limit}&sort=popular`
  )
  return data?.items ?? []
}

export async function getStats(): Promise<PublicStats | null> {
  return apiFetch<PublicStats>(`/stats`)
}
