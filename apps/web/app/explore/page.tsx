import type { Metadata } from "next"

import { ExploreTabs } from "@/components/explore/ExploreTabs"
import { FreshnessTab } from "@/components/explore/FreshnessTab"
import { LicensesTab } from "@/components/explore/LicensesTab"
import { MLTasksTab } from "@/components/explore/MLTasksTab"
import { ModalitiesTab } from "@/components/explore/ModalitiesTab"
import { ModelsTab } from "@/components/explore/ModelsTab"
import { OverviewTab } from "@/components/explore/OverviewTab"
import { SourcesTab } from "@/components/explore/SourcesTab"
import {
  getCatalogFacets,
  getDatasetBySlug,
  getDatasetsByModality,
  getFreshnessSnapshot,
  getMLTaskStats,
  getModelStats,
  getRecentlyUpdated,
  getSourcesSummary,
  getStats,
  getTrendingDatasets,
  listModels,
  searchDatasets,
} from "@/lib/data"
import type { CatalogFacets, FreshnessSnapshot } from "@/lib/api-client"
import type { Dataset, Modality } from "@/lib/types"
import { formatNumber } from "@/lib/utils"

export const revalidate = 3600

export function generateMetadata(): Metadata {
  return {
    title: "Explore datasets — Datacrawlr",
    description:
      "Browse every dataset Datacrawlr indexes — by modality, ML task, source, license, and freshness.",
    openGraph: {
      title: "Explore datasets · Datacrawlr",
      description:
        "Six lenses on the full Datacrawlr catalog — modality, ML task, source, license, and freshness.",
    },
  }
}

const VISIBLE_MODALITIES: Modality[] = [
  "text",
  "image",
  "audio",
  "video",
  "tabular",
  "multimodal",
  "graph",
  "time_series",
]

const LICENSE_TYPES = [
  "permissive",
  "copyleft",
  "non_commercial",
  "restrictive",
  "proprietary",
  "public_domain",
  "unknown",
] as const

export default async function ExplorePage() {
  // Fan out every fetch in parallel. Each rail has its own `.catch()` so a
  // single endpoint outage degrades that section to an empty state without
  // taking the whole page down.
  const [
    stats,
    trending,
    recent,
    mlTasks,
    sources,
    facets,
    freshness,
    modalityBlocks,
    licenseBlocks,
    modelList,
    modelStats,
  ] = await Promise.all([
    getStats().catch(() => null),
    getTrendingDatasets(10).catch(() => []),
    getRecentlyUpdated(6).catch(() => []),
    getMLTaskStats().catch(() => []),
    getSourcesSummary().catch(() => []),
    getCatalogFacets().catch(
      (): CatalogFacets => ({
        modality: {} as Record<string, number>,
        licenseType: {} as Record<string, number>,
        sourcePlatform: {} as Record<string, number>,
        language: {} as Record<string, number>,
        mlTask: {} as Record<string, number>,
      })
    ),
    getFreshnessSnapshot().catch(
      (): FreshnessSnapshot => ({
        buckets: [],
        timeline: [],
        activeSources: [],
      })
    ),
    Promise.all(
      VISIBLE_MODALITIES.map(async (m) => ({
        modality: m,
        datasets: await getDatasetsByModality(m, 6).catch(() => []),
      }))
    ),
    Promise.all(
      LICENSE_TYPES.map(async (type) => {
        const res = await searchDatasets(
          "",
          { license: [type] },
          1,
          3
        ).catch(() => null)
        return { type, samples: res?.results ?? [] }
      })
    ),
    listModels().catch(() => ({ items: [], total: 0 })),
    getModelStats().catch(() => null),
  ])

  const totalDatasets = stats?.totalDatasets ?? 0
  const totalSources = stats?.totalSources ?? 0
  const modalityCounts = facets.modality
  const licenseCounts = facets.licenseType
  const modalityCount =
    Object.values(modalityCounts).filter((n) => n > 0).length ||
    new Set(trending.map((d) => d.modality)).size ||
    9
  const recentCount = recent.length

  // Hydrate freshness bucket samples with the dataset rows we'll need to
  // render their name + description. We dedupe + only fetch slugs we don't
  // already have from the trending/recent pulls.
  const fromMemory = new Map<string, Dataset>(
    [...trending, ...recent].map((d) => [d.slug, d])
  )
  const missing = new Set<string>()
  for (const b of freshness.buckets) for (const s of b.sampleSlugs)
    if (!fromMemory.has(s)) missing.add(s)
  const hydrated = await Promise.all(
    Array.from(missing).map((s) => getDatasetBySlug(s).catch(() => null))
  )
  for (const d of hydrated) if (d) fromMemory.set(d.slug, d)

  const modalitiesTabBlocks = modalityBlocks.map((b) => ({
    modality: b.modality,
    count: modalityCounts[b.modality] ?? b.datasets.length,
    datasets: b.datasets,
  }))

  const licenseTabBlocks = licenseBlocks
    .map((b) => ({
      type: b.type as (typeof LICENSE_TYPES)[number],
      count: licenseCounts[b.type] ?? 0,
      samples: b.samples,
    }))
    .sort((a, b) => b.count - a.count)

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
          modalities={
            <ModalitiesTab
              blocks={modalitiesTabBlocks}
              modalityCounts={modalityCounts}
            />
          }
          mlTasks={<MLTasksTab tasks={mlTasks} />}
          sources={<SourcesTab sources={sources} />}
          licenses={
            <LicensesTab blocks={licenseTabBlocks} counts={licenseCounts} />
          }
          freshness={
            <FreshnessTab snapshot={freshness} sampleIndex={fromMemory} />
          }
          models={
            <ModelsTab
              totalModels={modelStats?.totalModels ?? modelList.items.length}
              byAccessType={
                modelStats?.byAccessType ??
                modelList.items.reduce<Record<string, number>>((acc, m) => {
                  acc[m.accessType] = (acc[m.accessType] ?? 0) + 1
                  return acc
                }, {})
              }
              topOpenWeights={modelList.items
                .filter(
                  (m) =>
                    m.accessType === "open-weights" ||
                    m.accessType === "open-source"
                )
                .sort(
                  (a, b) =>
                    (b.compositeScore ?? 0) - (a.compositeScore ?? 0)
                )
                .slice(0, 6)}
              topCommercial={modelList.items
                .filter((m) => m.accessType === "commercial-api")
                .sort(
                  (a, b) =>
                    (b.compositeScore ?? 0) - (a.compositeScore ?? 0)
                )
                .slice(0, 6)}
              topByComposite={modelList.items
                .slice()
                .sort(
                  (a, b) =>
                    (b.compositeScore ?? 0) - (a.compositeScore ?? 0)
                )
                .slice(0, 6)}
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
