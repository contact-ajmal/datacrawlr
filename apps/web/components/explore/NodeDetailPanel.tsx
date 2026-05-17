"use client"

import { useEffect, useState } from "react"
import Link from "next/link"
import { ArrowUpRight, ChevronLeft } from "lucide-react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { getDatasetBySlug } from "@/lib/data"
import { MODALITY_SWATCH } from "@/lib/modality-colors"
import type { Dataset, GraphEdge } from "@/lib/types"
import { formatBytes, formatNumber } from "@/lib/utils"

interface Connection {
  slug: string
  name: string
  kind: GraphEdge["kind"]
  weight: number
}

interface NodeDetailPanelProps {
  slug: string
  connections: Connection[]
  onBack: () => void
}

const KIND_LABEL: Record<GraphEdge["kind"], string> = {
  derived: "Derived from / to",
  similar: "Similar to",
  benchmark: "Benchmarked against",
  cites: "Cites / cited by",
}

export function NodeDetailPanel({
  slug,
  connections,
  onBack,
}: NodeDetailPanelProps) {
  const [dataset, setDataset] = useState<Dataset | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    let active = true
    setLoading(true)
    getDatasetBySlug(slug)
      .then((d) => {
        if (!active) return
        setDataset(d)
        setLoading(false)
      })
      .catch(() => {
        if (!active) return
        setDataset(null)
        setLoading(false)
      })
    return () => {
      active = false
    }
  }, [slug])

  if (loading) {
    return (
      <div className="text-tertiary text-caption">Loading dataset…</div>
    )
  }
  if (!dataset) {
    return (
      <div className="text-tertiary text-caption">
        Dataset not found.
      </div>
    )
  }

  const grouped: Record<GraphEdge["kind"], Connection[]> = {
    derived: [],
    similar: [],
    benchmark: [],
    cites: [],
  }
  for (const c of connections) grouped[c.kind].push(c)

  return (
    <div className="space-y-5">
      <Button
        variant="ghost"
        size="sm"
        onClick={onBack}
        className="-ml-2"
      >
        <ChevronLeft className="size-3.5" aria-hidden="true" />
        Back to filters
      </Button>

      <div>
        <h3 className="text-h4 font-semibold tracking-tight">{dataset.name}</h3>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Badge variant="neutral" className="gap-1.5">
            <span
              aria-hidden="true"
              className="size-2 shrink-0 rounded-full"
              style={{ background: MODALITY_SWATCH[dataset.modality] }}
            />
            {dataset.modality}
          </Badge>
          <Badge variant="neutral">
            {formatNumber(dataset.size.rows)} rows
          </Badge>
          <Badge variant="neutral">{formatBytes(dataset.size.bytes)}</Badge>
        </div>
        {dataset.tags.length > 0 ? (
          <div className="mt-3 flex flex-wrap gap-1.5">
            {dataset.tags.slice(0, 5).map((tag) => (
              <Badge key={tag} variant="neutral">
                {tag}
              </Badge>
            ))}
          </div>
        ) : null}
      </div>

      <div>
        <div className="text-primary text-caption mb-3 font-semibold uppercase tracking-wider">
          Connections
        </div>
        {connections.length === 0 ? (
          <p className="text-tertiary text-caption">
            No 1-hop connections in the visible graph.
          </p>
        ) : (
          <div className="space-y-4">
            {(Object.keys(grouped) as GraphEdge["kind"][]).map((kind) => {
              const group = grouped[kind]
              if (group.length === 0) return null
              return (
                <div key={kind}>
                  <div className="text-tertiary text-micro mb-1.5 font-mono uppercase tracking-wider">
                    {KIND_LABEL[kind]}
                  </div>
                  <ul className="flex flex-col">
                    {group.map((c) => (
                      <li
                        key={`${kind}-${c.slug}`}
                        className="border-subtle border-b last:border-0"
                      >
                        <Link
                          href={`/datasets/${c.slug}`}
                          className="hover:bg-overlay text-secondary hover:text-primary -mx-2 flex items-center justify-between gap-2 rounded-md px-2 py-2 text-caption transition-colors"
                        >
                          <span className="truncate">{c.name}</span>
                          <span className="text-tertiary text-micro shrink-0 font-mono">
                            {(c.weight * 100).toFixed(0)}%
                          </span>
                        </Link>
                      </li>
                    ))}
                  </ul>
                </div>
              )
            })}
          </div>
        )}
      </div>

      <Button asChild className="w-full">
        <Link href={`/datasets/${slug}`}>
          Open full page
          <ArrowUpRight className="size-3.5" aria-hidden="true" />
        </Link>
      </Button>
    </div>
  )
}
