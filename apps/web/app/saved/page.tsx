"use client"

import { useEffect, useState } from "react"
import Link from "next/link"
import { motion } from "framer-motion"
import { Bookmark, Compass, X } from "lucide-react"
import { toast } from "sonner"

import { DatasetCard } from "@/components/dataset/DatasetCard"
import { EmptyState } from "@/components/shared/EmptyState"
import { Button } from "@/components/ui/button"
import { getDatasetBySlug } from "@/lib/data"
import { useSaved } from "@/lib/stores/saved"
import type { Dataset } from "@/lib/types"

export default function SavedPage() {
  const ids = useSaved((s) => s.ids)
  const remove = useSaved((s) => s.remove)
  const clear = useSaved((s) => s.clear)
  const [mounted, setMounted] = useState(false)
  const [datasets, setDatasets] = useState<Dataset[]>([])

  useEffect(() => setMounted(true), [])

  useEffect(() => {
    let active = true
    Promise.all(ids.map((slug) => getDatasetBySlug(slug)))
      .then((rows) => {
        if (active) setDatasets(rows.filter((d): d is Dataset => d !== null))
      })
      .catch(() => {
        if (active) setDatasets([])
      })
    return () => {
      active = false
    }
  }, [ids])

  if (!mounted) {
    return (
      <main id="main" className="mx-auto max-w-7xl px-4 py-12 md:px-6" />
    )
  }

  if (datasets.length === 0) {
    return (
      <main id="main" className="mx-auto max-w-7xl px-4 py-12 md:px-6">
        <EmptyState
          icon={Bookmark}
          title="No saved datasets yet"
          description="Click the Save button on any dataset detail page to keep it here."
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
            Saved datasets
          </h1>
          <p className="text-secondary text-lead mt-3">
            {datasets.length}{" "}
            {datasets.length === 1 ? "dataset" : "datasets"} you bookmarked.
          </p>
        </div>
        <Button
          variant="ghost"
          size="sm"
          onClick={() => {
            clear()
            toast("Cleared all saved datasets")
          }}
        >
          Clear all
        </Button>
      </header>

      <ul className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
        {datasets.map((dataset) => (
          <li key={dataset.id} className="group relative">
            <DatasetCard dataset={dataset} />
            <motion.button
              type="button"
              whileTap={{ scale: 0.96 }}
              onClick={(e) => {
                e.preventDefault()
                e.stopPropagation()
                remove(dataset.slug)
                toast(`Removed ${dataset.name}`)
              }}
              aria-label={`Remove ${dataset.name} from saved`}
              className="bg-overlay/85 border-subtle text-tertiary hover:text-danger absolute left-3 top-3 z-20 inline-flex items-center gap-1 rounded-md border p-1.5 opacity-0 backdrop-blur-sm transition-opacity focus-visible:opacity-100 group-hover:opacity-100"
            >
              <X className="size-3" aria-hidden="true" />
              <span className="text-micro">Remove</span>
            </motion.button>
          </li>
        ))}
      </ul>
    </main>
  )
}
