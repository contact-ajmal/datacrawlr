import type { Metadata } from "next"

import { PageTransition } from "@/components/motion/PageTransition"
import { SearchPageClient } from "@/components/search/SearchPageClient"
import { searchDatasets } from "@/lib/data"

export const metadata: Metadata = {
  title: "Search",
  description:
    "Semantic search across HuggingFace, Kaggle, GitHub, and research papers.",
  openGraph: {
    title: "Search · Datacrawlr",
    description:
      "Semantic search across HuggingFace, Kaggle, GitHub, and research papers.",
  },
}

interface SearchPageProps {
  searchParams: Promise<{ q?: string; page?: string }>
}

const PAGE_SIZE = 20

export default async function SearchPage({ searchParams }: SearchPageProps) {
  const { q = "", page: pageParam } = await searchParams
  // Tolerate garbage in ?page= — clamp to 1 rather than throwing so a
  // bad share-link still returns the first page of results.
  const page = Math.max(1, Number.parseInt(pageParam ?? "1", 10) || 1)
  // Kick the search off on the server but DON'T await it. The promise gets
  // handed to the client component, which `use()`s it inside two Suspense
  // boundaries so the synthesis card and the result list stream into place
  // independently as the response arrives.
  const initialResultsPromise = searchDatasets(q, undefined, page, PAGE_SIZE)
  return (
    <PageTransition>
      <SearchPageClient
        query={q}
        initialPage={page}
        pageSize={PAGE_SIZE}
        initialResultsPromise={initialResultsPromise}
      />
    </PageTransition>
  )
}
