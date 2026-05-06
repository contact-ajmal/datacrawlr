import type { Metadata } from "next"

import { SearchPageClient } from "@/components/search/SearchPageClient"

export const metadata: Metadata = {
  title: "Search — Datacrawlr",
  description:
    "Semantic search across HuggingFace, Kaggle, GitHub, and research papers.",
}

interface SearchPageProps {
  searchParams: Promise<{ q?: string }>
}

export default async function SearchPage({ searchParams }: SearchPageProps) {
  const { q = "" } = await searchParams
  return <SearchPageClient query={q} />
}
