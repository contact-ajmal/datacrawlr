"use client"

import { useEffect, useState } from "react"
import Link from "next/link"

import { Badge } from "@/components/ui/badge"
import { getDatasets } from "@/lib/data"
import { MODALITY_SWATCH } from "@/lib/modality-colors"
import type { Dataset } from "@/lib/types"

export function MobileFallback() {
  const [sorted, setSorted] = useState<Dataset[]>([])

  useEffect(() => {
    let active = true
    getDatasets(200)
      .then((rows) => {
        if (!active) return
        setSorted(rows.slice().sort((a, b) => b.popularity - a.popularity))
      })
      .catch(() => {
        if (active) setSorted([])
      })
    return () => {
      active = false
    }
  }, [])

  return (
    <div className="bg-base min-h-[calc(100vh-56px)]">
      <div className="border-subtle bg-elevated/40 text-secondary text-caption border-b px-4 py-3 text-center">
        The constellation view is best on desktop. Open Datacrawlr on a larger
        screen to explore the graph.
      </div>
      <ul className="mx-auto max-w-2xl px-4 py-6">
        {sorted.map((d) => (
          <li
            key={d.id}
            className="border-subtle border-b last:border-0"
          >
            <Link
              href={`/datasets/${d.slug}`}
              className="hover:bg-elevated -mx-2 block rounded-md px-2 py-3 transition-colors"
            >
              <div className="flex items-center gap-2">
                <span
                  aria-hidden="true"
                  className="size-2 shrink-0 rounded-full"
                  style={{ background: MODALITY_SWATCH[d.modality] }}
                />
                <span className="text-primary text-body min-w-0 flex-1 truncate font-medium">
                  {d.name}
                </span>
                <Badge variant="neutral" className="shrink-0">
                  {d.modality}
                </Badge>
              </div>
              <p className="text-tertiary text-caption mt-1 line-clamp-2">
                {d.description}
              </p>
            </Link>
          </li>
        ))}
      </ul>
    </div>
  )
}
