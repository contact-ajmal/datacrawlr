import type { Metadata } from "next"

import { DomainGrid } from "@/components/discovery/DomainGrid"
import { DiscoverySection } from "@/components/marketing/DiscoverySection"
import { Hero } from "@/components/marketing/Hero"
import { HomeCTA } from "@/components/marketing/HomeCTA"
import { SectionFade } from "@/components/marketing/SectionFade"
import { StatsStrip } from "@/components/marketing/StatsStrip"
import { TopModelsRail } from "@/components/marketing/TopModelsRail"
import { TrendingRail } from "@/components/marketing/TrendingRail"
import {
  getDatasets,
  getRecentlyUpdated,
  getStats,
  getTrendingDatasets,
  listModels,
} from "@/lib/data"

export const metadata: Metadata = {
  title: { absolute: "Datacrawlr — The dataset intelligence layer" },
  description:
    "Semantic search across every dataset and model in open ML — with AI summaries that tell you what to actually use.",
  alternates: { canonical: "/" },
  openGraph: {
    title: "Datacrawlr — The dataset intelligence layer",
    description:
      "Semantic search across every dataset and model in open ML — with AI summaries that tell you what to actually use.",
    type: "website",
    url: "/",
  },
}

export default async function Home() {
  // Each rail degrades to an empty array if the backend can't be reached
  // (e.g. CI build with the API down) instead of blowing up the page.
  const [trending, recentlyUpdated, pool, stats, modelList] = await Promise.all([
    getTrendingDatasets(8).catch(() => []),
    getRecentlyUpdated(3).catch(() => []),
    getDatasets(100).catch(() => []),
    getStats().catch(() => null),
    listModels().catch(() => ({ items: [], total: 0 })),
  ])
  const topModels = modelList.items
    .slice()
    .sort((a, b) => (b.compositeScore ?? 0) - (a.compositeScore ?? 0))
    .slice(0, 4)
  const underrated = pool
    .filter((d) => d.quality > 70 && d.popularity < 40)
    .slice(0, 3)
  const paperLike = new Set(["paper", "arxiv", "zenodo"])
  const fromPapers = pool
    .filter((d) => d.sources.some((s) => paperLike.has(String(s.provider))))
    .sort((a, b) => +new Date(b.lastUpdated) - +new Date(a.lastUpdated))
    .slice(0, 3)

  return (
    <main id="main">
      <Hero />
      <SectionFade>
        <StatsStrip stats={stats} />
      </SectionFade>
      <SectionFade>
        <DomainGrid />
      </SectionFade>
      <SectionFade>
        <TrendingRail datasets={trending} />
      </SectionFade>
      <SectionFade>
        <TopModelsRail models={topModels} />
      </SectionFade>
      <SectionFade>
        <DiscoverySection
          title="Recently updated"
          subtitle="What landed in the index this week."
          datasets={recentlyUpdated}
        />
      </SectionFade>
      <SectionFade>
        <DiscoverySection
          title="Underrated gems"
          subtitle="High-quality datasets the community hasn't found yet."
          datasets={underrated}
          variant="curator"
          altBg
        />
      </SectionFade>
      <SectionFade>
        <DiscoverySection
          title="From last week's papers"
          subtitle="Datasets newly cited in published research."
          datasets={fromPapers}
          variant="paper"
        />
      </SectionFade>
      <SectionFade>
        <HomeCTA />
      </SectionFade>
    </main>
  )
}
