// ----------------------------------------------------------------------------
// Data access layer.
//
// Every UI surface imports its data helpers from this module rather than
// touching `@/lib/mock-data` or `@/lib/api-client` directly. The runtime flag
// `NEXT_PUBLIC_USE_MOCK_DATA` decides which implementation answers each call,
// so we can develop the UI against fixtures and ship against the live backend
// without changing component code.
//
// Every dataset helper is async (returns a Promise) regardless of source — the
// mock variants resolve synchronously, the API variants over the network — so
// callers can `await` uniformly.
//
// Collections / curators are mock-only today; the API surface for those will
// come later. They're re-exported as-is.
// ----------------------------------------------------------------------------

import * as api from "./api-client"
import * as mock from "./mock-data"
import type {
  Collection,
  Dataset,
  GraphEdge,
  GraphNode,
  SearchFilters,
  SearchResult,
} from "./types"

const useMock = process.env.NEXT_PUBLIC_USE_MOCK_DATA === "true"

export interface PublicStats {
  totalDatasets: number
  totalSources: number
  totalRelationships: number
  lastUpdatedAt: string | null
}

export async function searchDatasets(
  q: string,
  filters?: SearchFilters
): Promise<SearchResult[]> {
  if (useMock) return mock.searchDatasets(q, filters)
  return api.searchDatasets(q, filters)
}

export async function getDatasetBySlug(slug: string): Promise<Dataset | null> {
  if (useMock) return mock.getDatasetBySlug(slug)
  return api.getDatasetBySlug(slug)
}

export async function getRelatedDatasets(
  slug: string,
  limit = 6
): Promise<Dataset[]> {
  if (useMock) return mock.getRelatedDatasets(slug, limit)
  return api.getRelatedDatasets(slug, limit)
}

export async function getGraph(
  focusSlug?: string
): Promise<{ nodes: GraphNode[]; edges: GraphEdge[] }> {
  if (useMock) return mock.getGraph(focusSlug)
  return api.getGraph(focusSlug)
}

export async function getTrendingDatasets(limit = 8): Promise<Dataset[]> {
  if (useMock) return mock.getTrendingDatasets(limit)
  return api.getTrendingDatasets(limit)
}

export async function getRecentlyUpdated(limit = 6): Promise<Dataset[]> {
  if (useMock) return mock.getRecentlyUpdated(limit)
  return api.getRecentlyUpdated(limit)
}

export async function getDatasets(limit = 100): Promise<Dataset[]> {
  if (useMock) return mock.datasets.slice(0, limit)
  return api.getDatasets(limit)
}

export async function getStats(): Promise<PublicStats | null> {
  if (useMock) {
    const sources = new Set<string>()
    for (const d of mock.datasets) for (const s of d.sources) sources.add(s.provider)
    const latest = mock.datasets
      .map((d) => +new Date(d.lastUpdated))
      .reduce((a, b) => (a > b ? a : b), 0)
    return {
      totalDatasets: mock.datasets.length,
      totalSources: sources.size,
      totalRelationships: mock.edges.length,
      lastUpdatedAt: latest ? new Date(latest).toISOString() : null,
    }
  }
  return api.getStats()
}

// --------------------------------------------------------------------------
// Collections + curators — backed by the live API as of Phase 7.x.
// The `useMock` toggle still routes through the fixtures so the UI works
// without a backend (and we don't lose the marketing-page snapshots used
// in screenshots).
// --------------------------------------------------------------------------

export async function getCollections(): Promise<Collection[]> {
  if (useMock) return mock.getCollections()
  return api.getCollections()
}

export async function getCollectionBySlug(
  slug: string
): Promise<Collection | null> {
  if (useMock) return mock.getCollectionBySlug(slug)
  return api.getCollectionBySlug(slug)
}

export async function getCollectionsByCurator(
  curatorId: string,
  excludeSlug?: string
): Promise<Collection[]> {
  if (useMock) return mock.getCollectionsByCurator(curatorId, excludeSlug)
  return api.getCollectionsByCurator(curatorId, excludeSlug)
}

// Legacy synchronous exports — only used by mock-driven surfaces.
// Server components hitting the live API should call `await getCollections()`
// instead so the per-request cache + revalidation kick in.
export { collections, curators } from "./mock-data"
