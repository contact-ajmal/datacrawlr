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

export interface Curator {
  id: string
  name: string
  avatar?: string
  bio: string
}

export interface Collection {
  id: string
  slug: string
  title: string
  description: string
  curator: Curator
  tag: string
  datasetSlugs: string[]
  createdAt: string
  updatedAt: string
  note: string
}
