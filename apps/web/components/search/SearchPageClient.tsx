"use client"

import { useEffect, useMemo, useState } from "react"
import { useRouter } from "next/navigation"
import { Compass, SearchX } from "lucide-react"

import { RefinePanel } from "@/components/ai/RefinePanel"
import { StaggerChildren } from "@/components/motion/StaggerChildren"
import { SearchAISynthesis } from "@/components/search/SearchAISynthesis"
import { SearchFiltersPanel } from "@/components/search/SearchFiltersPanel"
import { SearchResultCard } from "@/components/search/SearchResultCard"
import {
  type SortMode,
} from "@/components/search/SearchSortMenu"
import { SearchSubHeader } from "@/components/search/SearchSubHeader"
import { EmptyState } from "@/components/shared/EmptyState"
import { Button } from "@/components/ui/button"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet"
import { searchDatasets } from "@/lib/data"
import {
  toSearchFilters,
  useSearchFilters,
} from "@/lib/stores/search-filters"
import { buildSynthesis } from "@/lib/synthesis"
import type { SearchResult } from "@/lib/types"

interface SearchPageClientProps {
  query: string
}

export function SearchPageClient({ query }: SearchPageClientProps) {
  const router = useRouter()
  const filters = useSearchFilters()
  const clearAll = useSearchFilters((s) => s.clearAll)
  const [sort, setSort] = useState<SortMode>("relevance")
  const [filtersOpen, setFiltersOpen] = useState(false)
  const [refineOpen, setRefineOpen] = useState(false)
  const [highlightedId, setHighlightedId] = useState<string | null>(null)

  const filterPayload = toSearchFilters(filters)

  const [rawResults, setRawResults] = useState<SearchResult[]>([])

  useEffect(() => {
    let active = true
    searchDatasets(query, filterPayload)
      .then((rows) => {
        if (active) setRawResults(rows)
      })
      .catch(() => {
        if (active) setRawResults([])
      })
    return () => {
      active = false
    }
    // filterPayload is recomputed each render but its content drives results
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    query,
    filters.modality,
    filters.license,
    filters.source,
    filters.minSize,
    filters.maxSize,
    filters.minQuality,
    filters.updatedWithin,
  ])

  const results = useMemo(() => sortResults(rawResults, sort), [rawResults, sort])

  const synthesis = useMemo(() => buildSynthesis(query, results), [query, results])

  const onCitationClick = (id: string) => {
    const el = document.getElementById(`result-${id}`)
    if (!el) return
    el.scrollIntoView({ behavior: "smooth", block: "start" })
    setHighlightedId(id)
    window.setTimeout(() => setHighlightedId((curr) => (curr === id ? null : curr)), 1500)
  }

  return (
    <>
      <SearchSubHeader
        query={query}
        resultCount={results.length}
        sort={sort}
        onSortChange={setSort}
        onOpenFilters={() => setFiltersOpen(true)}
        onToggleRefine={() => setRefineOpen((v) => !v)}
        refineOpen={refineOpen}
      />

      <main id="main" className="mx-auto max-w-7xl px-4 py-8 md:px-6">
        <div className="grid grid-cols-1 gap-8 md:grid-cols-12">
          <aside className="hidden md:col-span-3 md:block">
            <div className="sticky top-[164px]">
              <SearchFiltersPanel />
            </div>
          </aside>

          <section className="md:col-span-9">
            <SearchAISynthesis
              synthesis={synthesis}
              onCitationClick={onCitationClick}
            />

            {results.length === 0 ? (
              <EmptyState
                icon={SearchX}
                title={`No datasets matched "${query || "your filters"}"`}
                description="Try broader terms or remove some filters."
                actions={
                  <>
                    <Button variant="secondary" onClick={clearAll}>
                      Clear filters
                    </Button>
                    <Button onClick={() => router.push("/")}>
                      <Compass className="size-4" aria-hidden="true" />
                      Browse trending
                    </Button>
                  </>
                }
              />
            ) : (
              <StaggerChildren as="ol" className="space-y-4" inView={false}>
                {results.map((r, i) => (
                  <SearchResultCard
                    key={r.id}
                    result={r}
                    index={i}
                    query={query}
                    highlighted={highlightedId === r.id}
                  />
                ))}
              </StaggerChildren>
            )}
          </section>
        </div>
      </main>

      <Sheet open={filtersOpen} onOpenChange={setFiltersOpen}>
        <SheetContent
          side="right"
          className="bg-base border-subtle w-80 overflow-y-auto border-l p-0"
        >
          <SheetHeader className="border-subtle border-b p-5">
            <SheetTitle className="text-h4">Filters</SheetTitle>
            <SheetDescription className="sr-only">
              Refine search results
            </SheetDescription>
          </SheetHeader>
          <SearchFiltersPanel inSheet />
        </SheetContent>
      </Sheet>

      <RefinePanel open={refineOpen} onClose={() => setRefineOpen(false)} />
    </>
  )
}

function sortResults(results: SearchResult[], sort: SortMode): SearchResult[] {
  const copy = results.slice()
  switch (sort) {
    case "relevance":
      return copy
    case "newest":
      return copy.sort(
        (a, b) => +new Date(b.lastUpdated) - +new Date(a.lastUpdated)
      )
    case "most-cited":
      return copy.sort(
        (a, b) =>
          (b.citations?.length ?? 0) - (a.citations?.length ?? 0) ||
          (b.downloads ?? 0) - (a.downloads ?? 0)
      )
    case "smallest":
      return copy.sort((a, b) => a.size.rows - b.size.rows)
    case "largest":
      return copy.sort((a, b) => b.size.rows - a.size.rows)
  }
}
