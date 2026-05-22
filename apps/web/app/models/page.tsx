import type { Metadata } from "next"
import Link from "next/link"
import { Search, Trophy } from "lucide-react"

import { ModelCard } from "@/components/models/ModelCard"
import { ModelFilterPanel } from "@/components/models/ModelFilterPanel"
import { ModelsPagination } from "@/components/models/ModelsPagination"
import {
  ModelsResultHeader,
  type ModelsSortMode,
} from "@/components/models/ModelsResultHeader"
import { EmptyState } from "@/components/shared/EmptyState"
import { HeroCard } from "@/components/shared/Cards"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { getModelStats, listModels, getLeaderboard } from "@/lib/data"
import type {
  BenchmarkName,
  Model,
  ModelAccessType,
  ModelFilters,
  Modality,
} from "@/lib/types"
import { formatNumber } from "@/lib/utils"

export const metadata: Metadata = {
  title: "Models directory — Datacrawlr",
  description:
    "Every open-weights and commercial LLM, indexed with benchmark scores, pricing, and the datasets they were trained on.",
  openGraph: {
    title: "Models directory · Datacrawlr",
    description:
      "Open-weights and commercial models with benchmark scores, pricing, and license terms.",
  },
}

export const revalidate = 3600

const ACCESS_LABEL: Record<string, string> = {
  "open-weights": "Open weights",
  "open-source": "Open source",
  "commercial-api": "Commercial API",
  "closed-weights": "Closed weights",
}

const MODALITY_LABEL: Record<string, string> = {
  text: "Text-only",
  image: "Vision",
  audio: "Audio",
  multimodal: "Multimodal",
}

const LICENSE_LABEL: Record<string, string> = {
  permissive: "Permissive",
  copyleft: "Copyleft",
  non_commercial: "Non-commercial",
  proprietary: "Proprietary",
}

interface ModelsPageProps {
  searchParams: Promise<Record<string, string | string[] | undefined>>
}

interface ActiveChip {
  key: string
  value: string
  label: string
}

const QUICK_LINKS: { label: string; href: string }[] = [
  { label: "Frontier open-weights", href: "/models?access_type=open-weights&min_params=100000000000&sort=composite_score" },
  { label: "Free via OpenRouter", href: "/models?has_free_tier=true" },
  { label: "Under 10B params", href: "/models?max_params=10000000000" },
  { label: "Multimodal", href: "/models?modality=multimodal" },
  { label: "Code-focused", href: "/models?tag=code" },
  { label: "Commercial APIs", href: "/models?access_type=commercial-api&sort=composite_score" },
  { label: "Latest releases", href: "/models?sort=newest" },
  { label: "Top on MMLU-Pro", href: "/models?leaderboard=mmlu-pro" },
]

const LEADERBOARD_CARDS: {
  title: string
  benchmark: BenchmarkName
  blurb: string
}[] = [
  {
    title: "Best for reasoning",
    benchmark: "mmlu-pro",
    blurb: "Hardest test of broad knowledge + multi-step reasoning.",
  },
  {
    title: "Best for code",
    benchmark: "humaneval",
    blurb: "Standard pass@1 generation benchmark for programming.",
  },
  {
    title: "Best for math",
    benchmark: "math",
    blurb: "Olympiad-style mathematical problem solving.",
  },
]

function asArray(v: string | string[] | undefined): string[] {
  if (!v) return []
  return Array.isArray(v) ? v : [v]
}

function buildFilters(
  params: Record<string, string | string[] | undefined>
): ModelFilters {
  const filters: ModelFilters = {}
  const accessType = asArray(params.access_type) as ModelAccessType[]
  if (accessType.length) filters.accessType = accessType
  const orgs = asArray(params.organization)
  if (orgs.length) filters.organization = orgs
  const modality = asArray(params.modality) as Modality[]
  if (modality.length) filters.modality = modality
  const licenseType = asArray(params.license_type) as ModelFilters["licenseType"]
  if (licenseType?.length) filters.licenseType = licenseType
  const minP = Number(params.min_params)
  if (!Number.isNaN(minP) && minP > 0) filters.minParameters = minP
  const maxP = Number(params.max_params)
  if (!Number.isNaN(maxP) && maxP > 0) filters.maxParameters = maxP
  if (params.commercial_use === "allowed") filters.commercialUseOnly = true
  if (params.has_free_tier === "true") filters.freeTierOnly = true
  return filters
}

function activeChips(
  params: Record<string, string | string[] | undefined>
): ActiveChip[] {
  const chips: ActiveChip[] = []
  for (const v of asArray(params.access_type)) {
    chips.push({ key: "access_type", value: v, label: ACCESS_LABEL[v] ?? v })
  }
  for (const v of asArray(params.organization)) {
    chips.push({ key: "organization", value: v, label: v })
  }
  for (const v of asArray(params.modality)) {
    chips.push({
      key: "modality",
      value: v,
      label: MODALITY_LABEL[v] ?? v,
    })
  }
  for (const v of asArray(params.license_type)) {
    chips.push({
      key: "license_type",
      value: v,
      label: LICENSE_LABEL[v] ?? v,
    })
  }
  const minP = params.min_params
  if (typeof minP === "string" && Number(minP) > 0) {
    chips.push({
      key: "min_params",
      value: minP,
      label: `≥ ${humanParams(Number(minP))}`,
    })
  }
  const maxP = params.max_params
  if (typeof maxP === "string" && Number(maxP) > 0) {
    chips.push({
      key: "max_params",
      value: maxP,
      label: `≤ ${humanParams(Number(maxP))}`,
    })
  }
  const ctx = params.min_context
  if (typeof ctx === "string" && ctx) {
    chips.push({
      key: "min_context",
      value: ctx,
      label: `Context ≥ ${humanContext(Number(ctx))}`,
    })
  }
  if (params.commercial_use === "allowed") {
    chips.push({
      key: "commercial_use",
      value: "allowed",
      label: "Commercial allowed",
    })
  }
  if (params.has_benchmarks === "true") {
    chips.push({
      key: "has_benchmarks",
      value: "true",
      label: "Has benchmarks",
    })
  }
  if (params.has_free_tier === "true") {
    chips.push({
      key: "has_free_tier",
      value: "true",
      label: "Free tier",
    })
  }
  return chips
}

function humanParams(n: number): string {
  if (n >= 1e12) return `${(n / 1e12).toFixed(0)}T`
  if (n >= 1e9) return `${(n / 1e9).toFixed(0)}B`
  if (n >= 1e6) return `${(n / 1e6).toFixed(0)}M`
  return String(n)
}

function humanContext(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(0)}M`
  if (n >= 1_000) return `${Math.round(n / 1000)}K`
  return String(n)
}

function applyClientSideFilters(
  items: Model[],
  params: Record<string, string | string[] | undefined>
): Model[] {
  let out = items
  const ctx = Number(params.min_context)
  if (!Number.isNaN(ctx) && ctx > 0) {
    out = out.filter((m) => (m.contextWindow ?? 0) >= ctx)
  }
  if (params.has_benchmarks === "true") {
    out = out.filter((m) => m.benchmarkScores.length > 0)
  }
  if (params.commercial_use === "restricted") {
    out = out.filter((m) => m.commercialUseAllowed === false)
  }
  const tag = typeof params.tag === "string" ? params.tag : undefined
  if (tag) out = out.filter((m) => m.tags.includes(tag))
  return out
}

function applySort(items: Model[], sort: ModelsSortMode): Model[] {
  const list = items.slice()
  switch (sort) {
    case "composite_score":
      return list.sort(
        (a, b) => (b.compositeScore ?? -1) - (a.compositeScore ?? -1)
      )
    case "params_desc":
      return list.sort((a, b) => (b.parameters ?? 0) - (a.parameters ?? 0))
    case "newest":
      return list.sort((a, b) => {
        const ad = a.releasedAt ?? a.lastUpdated ?? "1970-01-01"
        const bd = b.releasedAt ?? b.lastUpdated ?? "1970-01-01"
        return bd.localeCompare(ad)
      })
    case "popularity":
      return list.sort((a, b) => b.popularityScore - a.popularityScore)
    case "cheapest": {
      const cost = (m: Model) =>
        m.pricing?.outputPerMillionTokens ?? Number.POSITIVE_INFINITY
      return list
        .filter((m) => m.pricing)
        .sort((a, b) => cost(a) - cost(b))
        .concat(list.filter((m) => !m.pricing))
    }
    case "largest_context":
      return list.sort(
        (a, b) => (b.contextWindow ?? 0) - (a.contextWindow ?? 0)
      )
  }
}

const PAGE_SIZE = 24

/**
 * Translate the page's UI sort token into the backend ``sort`` query.
 * Sorts the backend can answer directly fall through; the two
 * client-side-only options (``cheapest``, ``largest_context``) map to
 * the closest server sort so the *first page* is at least biased
 * toward the right ordering before the in-memory refinement.
 */
function backendSort(sort: ModelsSortMode): string | undefined {
  switch (sort) {
    case "composite_score":
      return "composite"
    case "params_desc":
      return "params"
    case "newest":
      return "released"
    case "popularity":
      return "popularity"
    case "cheapest":
      // No backend sort for output price; popularity is the safest
      // default until the API grows a price-based sort.
      return "popularity"
    case "largest_context":
      return "params"
  }
}

export default async function ModelsPage({ searchParams }: ModelsPageProps) {
  const params = await searchParams
  const filters = buildFilters(params)
  const sort = (params.sort as ModelsSortMode | undefined) ?? "composite_score"
  const leaderboardKey =
    typeof params.leaderboard === "string"
      ? (params.leaderboard as BenchmarkName)
      : null

  const pageParam = typeof params.page === "string" ? params.page : "1"
  const page = Math.max(1, Number.parseInt(pageParam, 10) || 1)

  const [stats, listing] = await Promise.all([
    getModelStats().catch(() => null),
    listModels(filters, page, PAGE_SIZE, backendSort(sort)).catch(() => ({
      items: [] as Model[],
      total: 0,
      page,
      pageSize: PAGE_SIZE,
    })),
  ])

  // Org list for the filter panel — top-10 by occurrence in the full
  // catalog. We get the full distribution off /stats/models when
  // available; otherwise fall back to counting the current page.
  const orgCounts = stats?.byOrganization ?? {}
  const organizations = Object.entries(orgCounts)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 10)
    .map(([k]) => k)
  const fallbackOrgs = Array.from(
    new Set(listing.items.map((m) => m.organization).filter(Boolean))
  ) as string[]
  const orgChoices = organizations.length > 0 ? organizations : fallbackOrgs

  let working = applyClientSideFilters(listing.items, params)
  if (leaderboardKey) {
    const board = await getLeaderboard(leaderboardKey, 50).catch(() => [])
    const slugSet = new Set(board.map((e) => e.model.slug))
    // Honor the upstream board ordering when leaderboard mode is on.
    working = board.map((e) => e.model).filter((m) => slugSet.has(m.slug))
    working = applyClientSideFilters(working, params)
  } else {
    working = applySort(working, sort)
  }

  const chips = activeChips(params)
  const hasActiveFilters = chips.length > 0 || Boolean(leaderboardKey)
  const isDefaultView = chips.length === 0 && !leaderboardKey

  const heroStats = computeHeroStats(stats, listing.items)

  return (
    <main id="main" className="mx-auto max-w-7xl px-6 pb-24">
      {/* a. Hero */}
      <section className="py-16">
        <p className="text-tertiary text-micro font-mono uppercase tracking-widest">
          Models directory
        </p>
        <h1 className="text-h1 mt-4 font-semibold tracking-tight">
          Every model worth knowing about.
        </h1>
        <p className="text-secondary text-lead mt-6 max-w-3xl">
          Open-weights and commercial. Benchmark scores, pricing, licenses,
          and the datasets each model was trained on — indexed from
          HuggingFace, OpenRouter, and public leaderboards. Updated daily.
        </p>
        <dl className="mt-10 flex flex-wrap gap-x-12 gap-y-4">
          <HeroStat
            label="Models indexed"
            value={formatNumber(heroStats.totalModels)}
          />
          <HeroStat
            label="Open-weights"
            value={formatNumber(heroStats.openWeights)}
          />
          <HeroStat
            label="Commercial APIs"
            value={formatNumber(heroStats.commercial)}
          />
          <HeroStat
            label="With benchmark scores"
            value={formatNumber(heroStats.withBenchmarks)}
          />
        </dl>
      </section>

      {/* b. Quick-link strip */}
      <div className="border-subtle mb-10 -mx-6 border-y px-6 py-4">
        <div className="flex items-center gap-2 overflow-x-auto md:flex-wrap md:overflow-visible">
          {QUICK_LINKS.map((q) => (
            <Link
              key={q.label}
              href={q.href}
              className="bg-elevated border-subtle text-secondary hover:border-strong hover:text-primary inline-flex shrink-0 items-center rounded-full border px-3 py-1 text-caption font-medium transition-colors"
            >
              {q.label}
            </Link>
          ))}
        </div>
      </div>

      {/* c. 12-col grid */}
      <div className="grid grid-cols-1 gap-8 lg:grid-cols-12">
        <aside className="hidden lg:col-span-3 lg:block">
          <div className="sticky top-20">
            <ModelFilterPanel
              organizations={orgChoices}
              activeCount={chips.length}
            />
          </div>
        </aside>

        <section className="lg:col-span-9">
          {leaderboardKey ? (
            <div className="bg-elevated border-subtle mb-4 flex items-center gap-3 rounded-md border p-3">
              <Trophy className="text-accent size-4" aria-hidden="true" />
              <p className="text-secondary text-caption">
                Sorted by the{" "}
                <span className="text-primary font-medium uppercase">
                  {leaderboardKey.replace(/-/g, " ")}
                </span>{" "}
                leaderboard. Filter pills still apply.
              </p>
              <Link
                href="/models"
                className="text-accent text-caption ml-auto shrink-0 underline-offset-4 hover:underline"
              >
                Clear leaderboard
              </Link>
            </div>
          ) : null}

          <ModelsResultHeader
            count={leaderboardKey ? working.length : listing.total}
            organizations={orgChoices}
            activeCount={chips.length}
            chips={chips}
          />

          {working.length === 0 ? (
            <EmptyState
              icon={Search}
              title="No models match those filters"
              description={
                hasActiveFilters
                  ? "Try removing a filter or widening the parameter range."
                  : "We don't have anything to show right now — check back shortly."
              }
              actions={
                hasActiveFilters ? (
                  <Button asChild variant="secondary">
                    <Link href="/models">Clear filters</Link>
                  </Button>
                ) : null
              }
              className="mt-12"
            />
          ) : (
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              {working.map((m) => (
                <ModelCard key={m.slug} model={m} />
              ))}
            </div>
          )}

          {/* Pagination — only when the route is reading the
              backend list (leaderboard mode replaces the list with
              the upstream ranking, which is its own scrolling
              window). Total comes from the backend so the page
              count reflects the *full* filtered set, not just the
              page-local refinements applied above. */}
          {!leaderboardKey && working.length > 0 ? (
            <ModelsPagination
              page={listing.page}
              pageSize={listing.pageSize}
              total={listing.total}
              searchParams={params}
            />
          ) : null}
        </section>
      </div>

      {/* d. Featured leaderboards — only on the default view */}
      {isDefaultView ? (
        <section className="mt-16">
          <div className="mb-6">
            <h2 className="text-h3 font-semibold tracking-tight">
              Browse by what you care about
            </h2>
            <p className="text-secondary text-caption mt-1">
              Featured leaderboards by what your model needs to do.
            </p>
          </div>
          <FeaturedLeaderboards items={LEADERBOARD_CARDS} />
        </section>
      ) : null}
    </main>
  )
}

function HeroStat({ label, value }: { label: string; value: string }) {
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

function computeHeroStats(
  stats: Awaited<ReturnType<typeof getModelStats>>,
  fallbackItems: Model[]
): {
  totalModels: number
  openWeights: number
  commercial: number
  withBenchmarks: number
} {
  if (stats) {
    return {
      totalModels: stats.totalModels,
      openWeights:
        (stats.byAccessType["open-weights"] ?? 0) +
        (stats.byAccessType["open-source"] ?? 0),
      commercial: stats.byAccessType["commercial-api"] ?? 0,
      withBenchmarks: stats.topBenchmarks.reduce(
        (m, b) => Math.max(m, b.topScore > 0 ? 1 : 0),
        0
      )
        ? stats.totalModels
        : 0,
    }
  }
  return {
    totalModels: fallbackItems.length,
    openWeights: fallbackItems.filter(
      (m) => m.accessType === "open-weights" || m.accessType === "open-source"
    ).length,
    commercial: fallbackItems.filter((m) => m.accessType === "commercial-api")
      .length,
    withBenchmarks: fallbackItems.filter((m) => m.benchmarkScores.length > 0)
      .length,
  }
}

interface LeaderboardCardSpec {
  title: string
  benchmark: BenchmarkName
  blurb: string
}

async function FeaturedLeaderboards({
  items,
}: {
  items: LeaderboardCardSpec[]
}) {
  const boards = await Promise.all(
    items.map((spec) =>
      getLeaderboard(spec.benchmark, 3)
        .then((entries) => ({ spec, entries }))
        .catch(() => ({ spec, entries: [] }))
    )
  )
  return (
    <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
      {boards.map(({ spec, entries }) => (
        <HeroCard key={spec.benchmark} className="flex h-full flex-col !p-6">
          <Trophy className="text-accent size-5" aria-hidden="true" />
          <h3 className="text-h4 mt-4 font-semibold tracking-tight">
            {spec.title}
          </h3>
          <p className="text-secondary text-caption mt-1">{spec.blurb}</p>
          <ol className="mt-4 flex flex-col gap-1.5">
            {entries.length === 0 ? (
              <li className="text-tertiary text-micro font-mono">
                No scores yet — check back after the next index pass.
              </li>
            ) : (
              entries.map((e) => (
                <li
                  key={e.model.slug}
                  className="text-secondary text-caption flex items-baseline justify-between gap-2"
                >
                  <span className="inline-flex min-w-0 items-baseline gap-2 truncate">
                    <span className="text-tertiary text-micro shrink-0 font-mono tabular-nums">
                      {e.rank}.
                    </span>
                    <span className="truncate font-mono">{e.model.name}</span>
                  </span>
                  <Badge variant="neutral" className="shrink-0 font-mono">
                    {e.score.toFixed(1)}
                  </Badge>
                </li>
              ))
            )}
          </ol>
          <Link
            href={`/models?leaderboard=${spec.benchmark}`}
            className="text-accent text-caption hover:text-accent-hover mt-auto pt-4 underline-offset-4 hover:underline"
          >
            See full leaderboard →
          </Link>
        </HeroCard>
      ))}
    </div>
  )
}
