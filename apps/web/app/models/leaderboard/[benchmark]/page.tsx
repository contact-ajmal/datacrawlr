import type { Metadata } from "next"
import Link from "next/link"
import { notFound } from "next/navigation"
import { ChevronRight, Trophy } from "lucide-react"

import { LeaderboardAccessToggle } from "@/components/models/LeaderboardAccessToggle"
import { HeroCard, StandardCard } from "@/components/shared/Cards"
import { Badge } from "@/components/ui/badge"
import { ALL_BENCHMARKS, BENCHMARK_META } from "@/lib/benchmarks"
import { getLeaderboard } from "@/lib/data"
import type {
  BenchmarkName,
  LeaderboardEntry,
  ModelAccessType,
} from "@/lib/types"
import { formatNumber, formatRelativeTime } from "@/lib/utils"

export const revalidate = 3600

interface LeaderboardPageProps {
  params: Promise<{ benchmark: string }>
  searchParams: Promise<{ access?: string }>
}

export function generateStaticParams() {
  return ALL_BENCHMARKS.map((benchmark) => ({ benchmark }))
}

export async function generateMetadata({
  params,
}: LeaderboardPageProps): Promise<Metadata> {
  const { benchmark } = await params
  const meta = BENCHMARK_META[benchmark as BenchmarkName]
  if (!meta)
    return { title: "Leaderboard not found · Datacrawlr" }
  return {
    title: `${meta.title} leaderboard — Datacrawlr`,
    description: meta.description,
    openGraph: {
      title: `${meta.title} leaderboard · Datacrawlr`,
      description: meta.description,
    },
  }
}

function parseAccessFilter(raw?: string): ModelAccessType[] | undefined {
  if (!raw) return undefined
  const valid: ModelAccessType[] = [
    "open-weights",
    "open-source",
    "commercial-api",
    "closed-weights",
  ]
  const tokens = raw
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean)
    .filter((t): t is ModelAccessType =>
      (valid as string[]).includes(t)
    )
  return tokens.length > 0 ? tokens : undefined
}

export default async function LeaderboardPage({
  params,
  searchParams,
}: LeaderboardPageProps) {
  const { benchmark: rawBenchmark } = await params
  const { access } = await searchParams
  const benchmark = rawBenchmark as BenchmarkName
  const meta = BENCHMARK_META[benchmark]
  if (!meta) notFound()

  const accessFilter = parseAccessFilter(access)
  const entries = await getLeaderboard(benchmark, 50, accessFilter).catch(
    () => [] as LeaderboardEntry[]
  )

  const stats = computeStats(entries)
  const otherBenchmarks = ALL_BENCHMARKS.filter((b) => b !== benchmark)

  return (
    <main id="main" className="mx-auto max-w-6xl px-6 pb-24">
      {/* a. Hero */}
      <section className="py-12">
        <nav
          className="text-tertiary text-caption mb-6"
          aria-label="Breadcrumb"
        >
          <ol className="flex flex-wrap items-center gap-1">
            <li>
              <Link href="/models" className="hover:text-primary">
                Models
              </Link>
            </li>
            <li aria-hidden="true">/</li>
            <li>Leaderboards</li>
            <li aria-hidden="true">/</li>
            <li className="text-secondary truncate" aria-current="page">
              {meta.title}
            </li>
          </ol>
        </nav>

        <div className="flex items-center gap-3">
          <Trophy className="text-accent size-6" aria-hidden="true" />
          <h1 className="text-h1 font-semibold tracking-tight">
            {meta.title} leaderboard
          </h1>
        </div>
        <p className="text-secondary text-lead mt-4 max-w-3xl">
          {meta.description}
        </p>

        <dl className="mt-8 flex flex-wrap gap-x-12 gap-y-4">
          <Stat label="Models scored" value={formatNumber(stats.count)} />
          <Stat
            label="Top score"
            value={
              stats.topScore !== null ? stats.topScore.toFixed(1) : "—"
            }
          />
          <Stat
            label="Score range"
            value={
              stats.minScore !== null && stats.maxScore !== null
                ? `${stats.minScore.toFixed(1)} – ${stats.maxScore.toFixed(1)}`
                : "—"
            }
          />
          <Stat
            label="Last measured"
            value={
              stats.lastMeasured
                ? formatRelativeTime(stats.lastMeasured)
                : "—"
            }
          />
        </dl>
      </section>

      {/* b. Access toggle */}
      <LeaderboardAccessToggle benchmark={benchmark} />

      {/* c. Table */}
      <section className="mt-6">
        {entries.length === 0 ? (
          <p className="text-tertiary text-caption">
            No models match those filters for this benchmark yet.
          </p>
        ) : (
          <ul className="flex flex-col gap-2">
            {entries.map((entry) => (
              <LeaderboardRow key={entry.model.slug} entry={entry} />
            ))}
          </ul>
        )}
      </section>

      {/* d. Methodology */}
      <section className="mt-16">
        <HeroCard className="p-6">
          <p className="text-tertiary text-micro font-mono uppercase tracking-widest">
            Methodology
          </p>
          <p className="text-secondary text-body mt-3 leading-relaxed">
            {meta.methodology}
          </p>
          <p className="text-tertiary text-caption mt-3 italic">
            Scores are aggregated from public sources (Open LLM Leaderboard,
            Artificial Analysis, vendor reports). Vendor-reported scores are
            marked on each model&apos;s detail page and treated with caution.
          </p>
        </HeroCard>
      </section>

      {/* e. Related leaderboards */}
      <section className="mt-16">
        <h2 className="text-h3 font-semibold tracking-tight">
          Compare on other benchmarks
        </h2>
        <p className="text-secondary text-caption mt-1">
          Different benchmarks reward different capabilities. Switch lenses.
        </p>
        <div className="mt-6 grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3">
          {otherBenchmarks.map((b) => (
            <Link
              key={b}
              href={`/models/leaderboard/${b}`}
              className="border-subtle bg-elevated/40 hover:border-strong group rounded-lg border p-4 transition-colors"
            >
              <div className="text-primary text-body font-semibold">
                {BENCHMARK_META[b].title}
              </div>
              <p className="text-tertiary text-caption mt-1 line-clamp-2">
                {BENCHMARK_META[b].description}
              </p>
              <span className="text-accent text-caption mt-3 inline-flex items-center font-medium opacity-0 transition-opacity group-hover:opacity-100">
                See leaderboard →
              </span>
            </Link>
          ))}
        </div>
      </section>
    </main>
  )
}

function LeaderboardRow({ entry }: { entry: LeaderboardEntry }) {
  const { model } = entry
  return (
    <li>
      <Link
        href={`/models/${model.slug}`}
        className="group block transition-transform duration-150 hover:-translate-y-0.5"
      >
        <StandardCard className="!p-4 group-hover:border-strong">
          <div className="grid grid-cols-[3rem_1fr_auto_auto] items-center gap-4">
            <span className="text-tertiary text-h3 font-mono tabular-nums">
              {entry.rank}
            </span>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                {model.organization ? (
                  <Badge variant="neutral" className="capitalize">
                    {model.organization}
                  </Badge>
                ) : null}
                <span className="text-primary text-body font-semibold truncate">
                  {model.name}
                </span>
              </div>
              <div className="text-tertiary text-micro mt-1 font-mono capitalize">
                {model.accessType.replace(/-/g, " ")}
                {model.parameters
                  ? ` · ${humanParams(model.parameters)}`
                  : ""}
              </div>
            </div>
            <div className="text-right">
              <div className="text-accent text-h4 font-mono tabular-nums">
                {entry.score.toFixed(1)}
              </div>
              <div className="text-tertiary text-micro mt-1 font-mono">
                {entry.scoreFormat}
              </div>
            </div>
            <ChevronRight
              className="text-tertiary group-hover:text-primary size-4 transition-colors"
              aria-hidden="true"
            />
          </div>
        </StandardCard>
      </Link>
    </li>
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

interface LeaderboardStats {
  count: number
  topScore: number | null
  minScore: number | null
  maxScore: number | null
  lastMeasured: string | null
}

function computeStats(entries: LeaderboardEntry[]): LeaderboardStats {
  if (entries.length === 0)
    return {
      count: 0,
      topScore: null,
      minScore: null,
      maxScore: null,
      lastMeasured: null,
    }
  const scores = entries.map((e) => e.score)
  const measuredAts = entries
    .map((e) => e.model.lastUpdated ?? e.model.indexedAt)
    .filter(Boolean)
    .sort()
  return {
    count: entries.length,
    topScore: scores[0],
    minScore: Math.min(...scores),
    maxScore: Math.max(...scores),
    lastMeasured: measuredAts.length
      ? measuredAts[measuredAts.length - 1]
      : null,
  }
}

function humanParams(n: number): string {
  if (n >= 1e12) return `${(n / 1e12).toFixed(1)}T`
  if (n >= 1e9) return `${(n / 1e9).toFixed(0)}B`
  if (n >= 1e6) return `${(n / 1e6).toFixed(0)}M`
  return formatNumber(n)
}
