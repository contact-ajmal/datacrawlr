import type { Metadata } from "next"

import { CompareView } from "@/components/compare/CompareView"
import { COMPARISON_MAX } from "@/lib/stores/comparison"
import { getDatasetBySlug } from "@/lib/data"
import type { Dataset } from "@/lib/types"

interface ComparePageProps {
  searchParams: Promise<{ ids?: string }>
}

export const metadata: Metadata = {
  title: "Compare datasets",
  description: "Side-by-side comparison of up to four datasets.",
  openGraph: {
    title: "Compare datasets · Datacrawlr",
    description: "Side-by-side comparison of up to four datasets.",
  },
}

export default async function ComparePage({ searchParams }: ComparePageProps) {
  const { ids: idsParam = "" } = await searchParams
  const slugs = idsParam
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean)
    .slice(0, COMPARISON_MAX)
  const unique: string[] = []
  const seen = new Set<string>()
  for (const slug of slugs) {
    if (seen.has(slug)) continue
    seen.add(slug)
    unique.push(slug)
  }
  const datasets = (
    await Promise.all(unique.map((s) => getDatasetBySlug(s)))
  ).filter((d): d is Dataset => d !== null)
  return <CompareView datasets={datasets} />
}
