"use client"

import { useEffect, useState } from "react"
import Link from "next/link"
import { Clock, Compass } from "lucide-react"
import { toast } from "sonner"

import { DatasetCard } from "@/components/dataset/DatasetCard"
import { EmptyState } from "@/components/shared/EmptyState"
import { Button } from "@/components/ui/button"
import { getDatasetBySlug } from "@/lib/data"
import { useHistory } from "@/lib/stores/history"
import type { Dataset } from "@/lib/types"
import { formatRelativeTime } from "@/lib/utils"

interface ResolvedEntry {
  dataset: Dataset
  viewedAt: string
}

export default function HistoryPage() {
  const entries = useHistory((s) => s.entries)
  const clear = useHistory((s) => s.clear)
  const [mounted, setMounted] = useState(false)
  const [resolved, setResolved] = useState<ResolvedEntry[]>([])

  useEffect(() => setMounted(true), [])

  useEffect(() => {
    let active = true
    Promise.all(
      entries.map(async (e) => {
        const dataset = await getDatasetBySlug(e.id).catch(() => null)
        return dataset ? { dataset, viewedAt: e.viewedAt } : null
      })
    )
      .then((rows) => {
        if (active)
          setResolved(rows.filter((x): x is ResolvedEntry => x !== null))
      })
      .catch(() => {
        if (active) setResolved([])
      })
    return () => {
      active = false
    }
  }, [entries])

  if (!mounted) {
    return (
      <main id="main" className="mx-auto max-w-7xl px-4 py-12 md:px-6" />
    )
  }

  if (resolved.length === 0) {
    return (
      <main id="main" className="mx-auto max-w-7xl px-4 py-12 md:px-6">
        <EmptyState
          icon={Clock}
          title="No recently viewed datasets"
          description="Open any dataset and it'll show up here for quick recall."
          actions={
            <Button asChild>
              <Link href="/">
                <Compass className="size-4" aria-hidden="true" />
                Browse trending
              </Link>
            </Button>
          }
        />
      </main>
    )
  }

  return (
    <main id="main" className="mx-auto max-w-7xl px-4 py-12 md:px-6">
      <header className="mb-10 flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-tertiary text-micro font-medium uppercase tracking-[0.2em]">
            Personal
          </p>
          <h1
            className="mt-3 font-semibold tracking-tight"
            style={{
              fontSize: "clamp(2.25rem, 4.5vw, 3.5rem)",
              lineHeight: 1.05,
              letterSpacing: "-0.02em",
            }}
          >
            Recently viewed
          </h1>
          <p className="text-secondary text-lead mt-3">
            {resolved.length}{" "}
            {resolved.length === 1 ? "dataset" : "datasets"}, sorted by most
            recent.
          </p>
        </div>
        <Button
          variant="ghost"
          size="sm"
          onClick={() => {
            clear()
            toast("Cleared history")
          }}
        >
          Clear history
        </Button>
      </header>

      <ul className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
        {resolved.map(({ dataset, viewedAt }) => (
          <li key={dataset.id}>
            <DatasetCard dataset={dataset} />
            <p className="text-tertiary text-micro mt-2 px-1 font-mono">
              Viewed {formatRelativeTime(viewedAt)}
            </p>
          </li>
        ))}
      </ul>
    </main>
  )
}
