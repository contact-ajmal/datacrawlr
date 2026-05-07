import type { Metadata } from "next"

import { DiscoverySection } from "@/components/marketing/DiscoverySection"
import { FeaturedCategories } from "@/components/marketing/FeaturedCategories"
import { Hero } from "@/components/marketing/Hero"
import { HomeCTA } from "@/components/marketing/HomeCTA"
import { SectionFade } from "@/components/marketing/SectionFade"
import { StatsStrip } from "@/components/marketing/StatsStrip"
import { TrendingRail } from "@/components/marketing/TrendingRail"
import {
  datasets,
  getRecentlyUpdated,
  getTrendingDatasets,
} from "@/lib/mock-data"

export const metadata: Metadata = {
  title: { absolute: "Datacrawlr — The dataset intelligence layer" },
  description:
    "Semantic search across HuggingFace, Kaggle, GitHub, and research papers — with AI summaries that tell you what to actually use.",
  alternates: { canonical: "/" },
  openGraph: {
    title: "Datacrawlr — The dataset intelligence layer",
    description:
      "Semantic search across HuggingFace, Kaggle, GitHub, and research papers — with AI summaries that tell you what to actually use.",
    type: "website",
    url: "/",
  },
}

export default function Home() {
  const trending = getTrendingDatasets(8)
  const recentlyUpdated = getRecentlyUpdated(3)
  const underrated = datasets
    .filter((d) => d.quality > 70 && d.popularity < 40)
    .slice(0, 3)
  const fromPapers = datasets
    .filter((d) => d.sources.some((s) => s.provider === "paper"))
    .sort((a, b) => +new Date(b.lastUpdated) - +new Date(a.lastUpdated))
    .slice(0, 3)

  return (
    <main id="main">
      <Hero />
      <SectionFade>
        <StatsStrip />
      </SectionFade>
      <SectionFade>
        <FeaturedCategories />
      </SectionFade>
      <SectionFade>
        <TrendingRail datasets={trending} />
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
