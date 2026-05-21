import type { Metadata } from "next"
import { notFound } from "next/navigation"

import { ModelDetailClient } from "@/components/models/ModelDetailClient"
import { ModelDetailHero } from "@/components/models/ModelDetailHero"
import { ModelDetailRail } from "@/components/models/ModelDetailRail"
import { ModelWarnings } from "@/components/models/ModelWarnings"
import {
  BenchmarksTab,
} from "@/components/models/tabs/BenchmarksTab"
import { DiscussionTab } from "@/components/models/tabs/DiscussionTab"
import {
  OverviewTab,
  type BenchmarkSnapshot,
} from "@/components/models/tabs/OverviewTab"
import { PricingTab } from "@/components/models/tabs/PricingTab"
import { ProvenanceTab } from "@/components/models/tabs/ProvenanceTab"
import { TrainingDataTab } from "@/components/models/tabs/TrainingDataTab"
import {
  getLeaderboard,
  getModelBySlug,
  getRelatedModels,
  getTrainingDatasetsForModel,
  listModels,
} from "@/lib/data"
import type { BenchmarkName } from "@/lib/types"

export const revalidate = 3600

interface ModelDetailPageProps {
  params: Promise<{ slug: string }>
}

export async function generateStaticParams() {
  // Pre-render the top-200 by composite score. If the API is down at build
  // time we fall back to an empty list and pages render on demand.
  try {
    const { items } = await listModels()
    return items
      .slice()
      .sort((a, b) => (b.compositeScore ?? 0) - (a.compositeScore ?? 0))
      .slice(0, 200)
      .map((m) => ({ slug: m.slug }))
  } catch {
    return []
  }
}

export async function generateMetadata({
  params,
}: ModelDetailPageProps): Promise<Metadata> {
  const { slug } = await params
  const m = await getModelBySlug(slug).catch(() => null)
  if (!m) return { title: "Model not found · Datacrawlr" }
  return {
    title: `${m.name} — Datacrawlr`,
    description: m.shortDescription,
    openGraph: {
      title: `${m.name} · Datacrawlr`,
      description: m.shortDescription,
      type: "article",
    },
    twitter: {
      card: "summary_large_image",
      title: `${m.name} · Datacrawlr`,
      description: m.shortDescription,
    },
  }
}

export default async function ModelDetailPage({
  params,
}: ModelDetailPageProps) {
  const { slug } = await params
  const model = await getModelBySlug(slug).catch(() => null)
  if (!model) notFound()

  // Parallel fetches: related, training datasets, and a leaderboard per
  // benchmark this model has scored so we can compute rank + top score.
  const benchmarkKeys = Array.from(
    new Set(model.benchmarkScores.map((s) => s.benchmark))
  )
  const [related, trainingDatasets, base, leaderboards] = await Promise.all([
    getRelatedModels(slug, 6).catch(() => []),
    getTrainingDatasetsForModel(slug).catch(() => []),
    model.baseModel ? getModelBySlug(model.baseModel).catch(() => null) : null,
    Promise.all(
      benchmarkKeys.map((b) =>
        getLeaderboard(b, 100)
          .then((entries) => [b, entries] as const)
          .catch(() => [b, []] as const)
      )
    ),
  ])

  // Compute per-benchmark rank within the leaderboard the helper returns.
  const ranks: Record<
    string,
    { rank: number; total: number; topScore: number }
  > = {}
  const snapshots: BenchmarkSnapshot[] = []
  for (const [benchmark, entries] of leaderboards) {
    const idx = entries.findIndex((e) => e.model.slug === slug)
    const ownScore = model.benchmarkScores.find((s) => s.benchmark === benchmark)
    if (!ownScore) continue
    const total = entries.length
    const rank = idx >= 0 ? idx + 1 : total + 1
    const topScore = entries.length > 0 ? entries[0].score : ownScore.score
    ranks[benchmark] = { rank, total, topScore }
    snapshots.push({
      benchmark: benchmark as BenchmarkName,
      score: ownScore.score,
      topScore,
      rank,
      totalWithScore: total,
    })
  }

  // Snapshot list shows the 4 benchmarks the model performs best on, ordered
  // by raw score.
  const overviewSnapshots = snapshots
    .slice()
    .sort((a, b) => b.score - a.score)
    .slice(0, 4)

  // Comparison row in the pricing calculator: a handful of cheaper / similar
  // commercial APIs for context.
  const { items: allModels } = await listModels().catch(() => ({
    items: [],
    total: 0,
  }))
  const comparisons = model.pricing
    ? allModels
        .filter(
          (m) =>
            m.slug !== model.slug &&
            m.pricing &&
            m.pricing.outputPerMillionTokens !== null
        )
        .sort(
          (a, b) =>
            (a.pricing!.outputPerMillionTokens ?? Number.POSITIVE_INFINITY) -
            (b.pricing!.outputPerMillionTokens ?? Number.POSITIVE_INFINITY)
        )
        .slice(0, 3)
    : []

  return (
    <div className="mx-auto max-w-7xl px-4 pb-24 md:px-6">
      <ModelDetailHero model={model} />
      <ModelWarnings warnings={model.warnings} />

      <ModelDetailClient
        rail={<ModelDetailRail model={model} related={related} />}
        slots={{
          overview: (
            <OverviewTab
              model={model}
              related={related}
              snapshots={overviewSnapshots}
            />
          ),
          benchmarks: <BenchmarksTab model={model} ranks={ranks} />,
          pricing: model.pricing ? (
            <PricingTab model={model} comparisons={comparisons} />
          ) : undefined,
          trainingData: (
            <TrainingDataTab model={model} datasets={trainingDatasets} />
          ),
          provenance: <ProvenanceTab model={model} baseModel={base} />,
          discussion: <DiscussionTab />,
        }}
      />
    </div>
  )
}
