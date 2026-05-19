export type Modality =
  | "text"
  | "image"
  | "audio"
  | "video"
  | "tabular"
  | "multimodal"
  | "graph"
  | "time_series"
  | "other"

export type SourceProvider =
  | "huggingface"
  | "kaggle"
  | "github"
  | "paper"
  | "blog"

// The backend's full source enum is wider than the legacy frontend list.
// We accept any string (so unknown platforms render gracefully) and surface
// the common ones for autocomplete.
export type SourcePlatform =
  | "huggingface"
  | "kaggle"
  | "openml"
  | "zenodo"
  | "figshare"
  | "dataverse"
  | "ckan"
  | "github"
  | "schema_org"
  | "arxiv"
  | "other"
  | (string & {})

export type WarningLevel = "info" | "warn" | "danger"

export interface Source {
  provider: SourceProvider
  url: string
  title: string
}

export interface Warning {
  level: WarningLevel
  title: string
  body: string
}

export interface SchemaField {
  name: string
  type: string
  description?: string
  nullable?: boolean
}

export interface Citation {
  title: string
  authors: string[]
  venue: string
  year: number
  url: string
}

export interface Dataset {
  id: string
  slug: string
  name: string
  description: string
  longDescription: string
  tags: string[]
  modality: Modality
  size: { rows: number; bytes: number }
  license: string
  sources: Source[]
  lastUpdated: string
  popularity: number
  quality: number
  warnings: Warning[]
  aiSummary: string
  schema?: SchemaField[]
  citations?: Citation[]
  downloads?: number
}

export interface GraphNode {
  id: string
  slug: string
  label: string
  modality: Modality
  size: number
}

export interface GraphEdge {
  source: string
  target: string
  kind: "derived" | "similar" | "benchmark" | "cites"
  weight: number
}

export interface SearchFilters {
  modality?: Modality[]
  license?: string[]
  source?: SourceProvider[]
  minSize?: number
  maxSize?: number
  minQuality?: number
  updatedWithin?: "24h" | "7d" | "30d" | "6mo" | "any"
}

export type SearchResult = Dataset & {
  matchExplanation: string
  matchScore: number
}

/**
 * One page of search results plus enough metadata to render a pager.
 * `total` is the full count across all pages; the component layer
 * derives `Math.ceil(total / pageSize)` for page-count.
 */
export interface SearchResponse {
  results: SearchResult[]
  total: number
  page: number
  pageSize: number
}

export interface Curator {
  id: string
  name: string
  avatar?: string
  bio: string
}

export interface CollectionFacets {
  /** What the collection is for — fine-tuning, evaluation, benchmarking, etc. */
  function?: string
  /** Domain the collection serves — healthcare, finance, retail, climate, etc. */
  industry?: string
  /** Who the collection is aimed at — ml-engineers, researchers, data-scientists. */
  audience?: string
}

export interface Collection {
  id: string
  slug: string
  title: string
  /** 1-line tagline shown on the card. */
  description: string
  /** Optional markdown body shown on the detail page. */
  longDescription?: string
  /** Optional CSS gradient override; falls back to gradientForId(slug). */
  coverGradient?: string
  curator: Curator
  /** Legacy display tag — kept so existing detail pages keep working. */
  tag: string
  facets?: CollectionFacets
  datasetSlugs: string[]
  /** Optional per-dataset curator note. The slug here must appear in
   *  `datasetSlugs`; missing entries fall back to slug-only rendering. */
  datasetEntries?: { slug: string; note?: string }[]
  /** Markdown body the curator writes about the picks. */
  curatorNote?: string
  /** Legacy alias for `curatorNote`. */
  note: string
  createdAt: string
  updatedAt: string
}

export interface DatasetSuggestion {
  slug: string
  name: string
  modality: Modality
  sourcePlatform: SourcePlatform
  description: string
  popularityScore: number
}

export interface DomainStat {
  slug: string
  label: string
  /** Lucide icon name as a string (resolved client-side via a registry). */
  icon: string
  count: number
  modalities: Modality[]
}
