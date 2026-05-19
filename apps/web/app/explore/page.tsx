import type { Metadata } from "next"

import { ExploreTabs } from "@/components/explore/ExploreTabs"
import { OverviewTab } from "@/components/explore/OverviewTab"
import {
  getMLTaskStats,
  getRecentlyUpdated,
  getStats,
  getTrendingDatasets,
} from "@/lib/data"
import { formatNumber } from "@/lib/utils"

export const metadata: Metadata = {
  title: "Explore",
  description:
    "Browse the full Datacrawlr catalog by modality, ML task, source, license, and freshness.",
  openGraph: {
    title: "Explore · Datacrawlr",
    description:
      "Every dataset, every angle — modality, task, source, license, and more.",
  },
}

// Revalidate hourly. The Overview rails surface real data but don't change
// minute to minute; the per-section helpers each have shorter caches that
// fold into this window.
export const revalidate = 3600

export default async function ExplorePage() {
  // Resolve everything we need for the page hero + Overview tab in parallel.
  // Each call has its own `.catch()` fallback so a single endpoint outage
  // (e.g. /search facets while OpenSearch is restarting) doesn't take down
  // the whole page.
  const [stats, trending, recent, mlTasks] = await Promise.all([
    getStats().catch(() => null),
    getTrendingDatasets(10).catch(() => []),
    getRecentlyUpdated(6).catch(() => []),
    getMLTaskStats().catch(() => []),
  ])

  const totalDatasets = stats?.totalDatasets ?? 0
  const totalSources = stats?.totalSources ?? 0
  // Number of distinct modalities across the trending sample. The /v1/stats
  // endpoint doesn't yet break out modality counts, so we approximate from
  // the trending pull — good enough for a hero badge.
  const modalityCount = new Set(trending.map((d) => d.modality)).size || 9
  const recentCount = recent.length

  return (
    <main id="main" className="bg-base">
      <div className="mx-auto max-w-7xl px-6 pb-24">
        <HeroBand
          totalDatasets={totalDatasets}
          totalSources={totalSources}
          modalityCount={modalityCount}
          recentCount={recentCount}
        />

        <ExploreTabs
          overview={
            <OverviewTab
              trending={trending}
              recent={recent}
              mlTasks={mlTasks}
            />
          }
        />
      </div>
    </main>
  )
}

interface HeroBandProps {
  totalDatasets: number
  totalSources: number
  modalityCount: number
  recentCount: number
}

function HeroBand({
  totalDatasets,
  totalSources,
  modalityCount,
  recentCount,
}: HeroBandProps) {
  return (
    <section className="py-16">
      <p className="text-tertiary text-micro font-mono uppercase tracking-widest">
        Explore
      </p>
      <h1 className="text-h1 mt-4 font-semibold tracking-tight">
        Every dataset, every angle.
      </h1>
      <p className="text-secondary text-lead mt-4 max-w-3xl">
        Datacrawlr indexes {formatNumber(totalDatasets)} datasets from{" "}
        {formatNumber(totalSources)} sources. Browse by what they&apos;re
        made of, what they&apos;re for, who made them, and how fresh they
        are.
      </p>
      <dl className="mt-8 flex flex-wrap gap-x-12 gap-y-4">
        <Stat label="Datasets" value={formatNumber(totalDatasets)} />
        <Stat label="Sources" value={formatNumber(totalSources)} />
        <Stat label="Modalities" value={String(modalityCount)} />
        <Stat label="Updated last 7 days" value={formatNumber(recentCount)} />
      </dl>
    </section>
  )
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dd className="text-h3 text-primary font-mono font-medium tabular-nums">
        {value}
      </dd>
      <dt className="text-tertiary text-micro mt-1 uppercase tracking-widest">
        {label}
      </dt>
    </div>
  )
}
