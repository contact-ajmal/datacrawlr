import type { Metadata } from "next"
import Link from "next/link"
import { redirect } from "next/navigation"
import { Sparkles } from "lucide-react"

import { CompareHeader } from "@/components/models/CompareHeader"
import { OpenAllLinks } from "@/components/models/OpenAllLinks"
import { HeroCard, StandardCard } from "@/components/shared/Cards"
import { Badge } from "@/components/ui/badge"
import { BENCHMARK_META } from "@/lib/benchmarks"
import { compareModels } from "@/lib/data"
import { MODEL_COMPARISON_MAX } from "@/lib/stores/model-comparison"
import type { BenchmarkName, Model } from "@/lib/types"
import { formatNumber, formatRelativeTime } from "@/lib/utils"

export const metadata: Metadata = {
  title: "Compare models — Datacrawlr",
  description:
    "Side-by-side benchmark scores, pricing, and licenses across up to four models.",
}

interface ComparePageProps {
  searchParams: Promise<{ ids?: string }>
}

export default async function ModelComparePage({
  searchParams,
}: ComparePageProps) {
  const { ids = "" } = await searchParams
  const slugs = ids
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean)
    .slice(0, MODEL_COMPARISON_MAX)

  if (slugs.length < 2) {
    // Need at least two models for a meaningful comparison.
    redirect("/models")
  }

  // Dedup while preserving order so the column layout is stable.
  const unique: string[] = []
  const seen = new Set<string>()
  for (const s of slugs) {
    if (!seen.has(s)) {
      seen.add(s)
      unique.push(s)
    }
  }

  const models = await compareModels(unique).catch(() => [] as Model[])
  if (models.length < 2) redirect("/models")

  const gridTemplate = `160px repeat(${models.length}, 1fr)`

  return (
    <main id="main" className="mx-auto max-w-7xl px-6 pb-24">
      {/* a. Hero */}
      <section className="py-10">
        <h1 className="text-h2 font-semibold tracking-tight">
          Comparing {models.length} models
        </h1>
        <p className="text-secondary text-caption mt-2">
          {models.map((m) => m.name).join(" · ")}
        </p>
      </section>

      {/* d. AI insight card (server-templated for v1) */}
      <section className="mb-8">
        <InsightCard models={models} />
      </section>

      {/* b. Sticky column header */}
      <CompareHeader
        models={models.map((m) => ({
          slug: m.slug,
          name: m.name,
          organization: m.organization,
        }))}
      />

      {/* c. Section-based comparison */}
      <div className="pt-8">
        <ComparisonSection title="Identity">
          <Row
            label="Organization"
            cells={models.map((m) => m.organization ?? "—")}
            gridTemplate={gridTemplate}
          />
          <Row
            label="Access type"
            cells={models.map((m) => m.accessType.replace(/-/g, " "))}
            gridTemplate={gridTemplate}
            capitalize
          />
          <Row
            label="License"
            cells={models.map((m) =>
              m.license ?? m.licenseType.replace(/_/g, " ")
            )}
            gridTemplate={gridTemplate}
          />
          <Row
            label="Released"
            cells={models.map((m) =>
              m.releasedAt
                ? new Date(m.releasedAt).toLocaleDateString()
                : "—"
            )}
            gridTemplate={gridTemplate}
          />
        </ComparisonSection>

        <ComparisonSection title="Architecture">
          <Row
            label="Architecture"
            cells={models.map((m) => m.architecture ?? "—")}
            gridTemplate={gridTemplate}
          />
          <Row
            label="Parameters"
            cells={models.map((m) => humanParams(m.parameters))}
            gridTemplate={gridTemplate}
            highlight="max"
            numeric={(m, i) => models[i].parameters ?? 0}
          />
          <Row
            label="Active params"
            cells={models.map((m) =>
              m.activeParameters && m.activeParameters !== m.parameters
                ? humanParams(m.activeParameters)
                : "—"
            )}
            gridTemplate={gridTemplate}
          />
          <Row
            label="Context window"
            cells={models.map((m) => humanContext(m.contextWindow))}
            gridTemplate={gridTemplate}
            highlight="max"
            numeric={(_m, i) => models[i].contextWindow ?? 0}
          />
          <Row
            label="Max output"
            cells={models.map((m) => humanContext(m.maxOutputTokens))}
            gridTemplate={gridTemplate}
          />
          <Row
            label="Input modalities"
            cells={models.map((m) => m.modalitiesInput.join(", ") || "—")}
            gridTemplate={gridTemplate}
            capitalize
          />
          <Row
            label="Output modalities"
            cells={models.map((m) => m.modalitiesOutput.join(", ") || "—")}
            gridTemplate={gridTemplate}
            capitalize
          />
          <Row
            label="Languages"
            cells={models.map((m) =>
              m.languages.length > 0
                ? m.languages.slice(0, 5).join(", ") +
                  (m.languages.length > 5
                    ? ` +${m.languages.length - 5}`
                    : "")
                : "—"
            )}
            gridTemplate={gridTemplate}
          />
        </ComparisonSection>

        <BenchmarksSection models={models} gridTemplate={gridTemplate} />

        {models.some((m) => m.pricing) ? (
          <ComparisonSection title="Pricing">
            <Row
              label="Input"
              cells={models.map((m) =>
                fmtPrice(m.pricing?.inputPerMillionTokens)
              )}
              gridTemplate={gridTemplate}
              highlight="min"
              numeric={(_m, i) =>
                models[i].pricing?.inputPerMillionTokens ?? null
              }
            />
            <Row
              label="Output"
              cells={models.map((m) =>
                fmtPrice(m.pricing?.outputPerMillionTokens)
              )}
              gridTemplate={gridTemplate}
              highlight="min"
              numeric={(_m, i) =>
                models[i].pricing?.outputPerMillionTokens ?? null
              }
            />
            <Row
              label="Cached input"
              cells={models.map((m) =>
                fmtPrice(m.pricing?.cachedInputPerMillionTokens)
              )}
              gridTemplate={gridTemplate}
            />
            <Row
              label="Free tier"
              cells={models.map((m) =>
                m.pricing?.freeTierAvailable ? "Yes" : "—"
              )}
              gridTemplate={gridTemplate}
            />
          </ComparisonSection>
        ) : null}

        <ComparisonSection title="Provenance">
          <Row
            label="Base model"
            cells={models.map((m) => m.baseModel ?? "—")}
            gridTemplate={gridTemplate}
          />
          <Row
            label="Training datasets linked"
            cells={models.map((m) =>
              String(
                new Set([
                  ...m.trainedOnDatasetSlugs,
                  ...m.finetunedOnDatasetSlugs,
                ]).size
              )
            )}
            gridTemplate={gridTemplate}
          />
          <Row
            label="Indexed"
            cells={models.map((m) => formatRelativeTime(m.indexedAt))}
            gridTemplate={gridTemplate}
          />
        </ComparisonSection>
      </div>

      {/* e. Open all */}
      <section className="mt-16 flex flex-col items-center gap-4 text-center">
        <OpenAllLinks slugs={models.map((m) => m.slug)} />
        <Link
          href="/models"
          className="text-tertiary text-caption hover:text-primary inline-flex items-center gap-1.5 transition-colors"
        >
          ← Back to all models
        </Link>
      </section>
    </main>
  )
}

// --------------------------------------------------------------------------
// Section + row primitives
// --------------------------------------------------------------------------

function ComparisonSection({
  title,
  children,
}: {
  title: string
  children: React.ReactNode
}) {
  return (
    <section className="mb-10">
      <h2 className="text-h4 mb-3 font-semibold tracking-tight">{title}</h2>
      <StandardCard className="!p-0 overflow-hidden">{children}</StandardCard>
    </section>
  )
}

interface RowProps {
  label: string
  cells: string[]
  gridTemplate: string
  /** Highlight the cell with the max or min numeric value. */
  highlight?: "max" | "min"
  /** Per-column numeric value used for highlight comparisons. */
  numeric?: (model: Model, index: number) => number | null
  capitalize?: boolean
}

function Row({
  label,
  cells,
  gridTemplate,
  highlight,
  numeric,
  capitalize,
}: RowProps) {
  // Compute which cell is the winner (max/min). Skip rendering an accent if
  // there's no winner (all equal or missing).
  let winnerIdx = -1
  if (highlight && numeric) {
    const values = cells.map((_, i) => numeric({} as Model, i))
    const present = values.filter(
      (v): v is number => v !== null && v !== undefined && v > 0
    )
    if (present.length >= 2) {
      const target =
        highlight === "max" ? Math.max(...present) : Math.min(...present)
      const allEqual = present.every((v) => v === target)
      if (!allEqual)
        winnerIdx = values.findIndex(
          (v) => v !== null && v !== undefined && v > 0 && v === target
        )
    }
  }

  return (
    <div
      className="border-subtle grid items-center gap-4 border-b px-5 py-3 last:border-b-0"
      style={{ gridTemplateColumns: gridTemplate }}
    >
      <span className="text-tertiary text-micro font-mono uppercase tracking-widest">
        {label}
      </span>
      {cells.map((cell, i) => (
        <span
          key={i}
          className={[
            "text-secondary text-caption truncate font-mono",
            capitalize ? "capitalize" : "",
            i === winnerIdx
              ? "border-accent text-accent border-l-2 pl-2 font-semibold"
              : "",
          ].join(" ")}
          title={cell}
        >
          {cell}
        </span>
      ))}
    </div>
  )
}

// --------------------------------------------------------------------------
// Benchmarks section — one row per benchmark any model in the set scored
// --------------------------------------------------------------------------

function BenchmarksSection({
  models,
  gridTemplate,
}: {
  models: Model[]
  gridTemplate: string
}) {
  // Union of benchmarks at least one model scored on.
  const benches = new Set<BenchmarkName>()
  for (const m of models)
    for (const s of m.benchmarkScores) benches.add(s.benchmark)
  if (benches.size === 0) return null
  const order = Array.from(benches)

  return (
    <section className="mb-10">
      <h2 className="text-h4 mb-3 font-semibold tracking-tight">Benchmarks</h2>
      <StandardCard className="!p-0 overflow-hidden">
        {order.map((benchmark) => {
          const scores = models.map(
            (m) =>
              m.benchmarkScores.find((s) => s.benchmark === benchmark)?.score ??
              null
          )
          const present = scores.filter((v): v is number => v !== null)
          const peak = present.length > 0 ? Math.max(...present) : 0
          const winner = peak > 0 ? scores.indexOf(peak) : -1
          return (
            <div
              key={benchmark}
              className="border-subtle grid items-center gap-4 border-b px-5 py-3 last:border-b-0"
              style={{ gridTemplateColumns: gridTemplate }}
            >
              <span className="text-tertiary text-micro font-mono uppercase tracking-widest">
                {BENCHMARK_META[benchmark]?.title ?? benchmark}
              </span>
              {scores.map((s, i) => (
                <div
                  key={i}
                  className={[
                    "text-secondary text-caption flex flex-col gap-1.5",
                    i === winner
                      ? "border-accent text-accent border-l-2 pl-2 font-semibold"
                      : "",
                  ].join(" ")}
                >
                  <span className="font-mono tabular-nums">
                    {s === null ? "—" : s.toFixed(1)}
                  </span>
                  {peak > 0 ? (
                    <span className="bg-elevated relative h-1.5 overflow-hidden rounded-full">
                      <span
                        className="bg-accent/70 absolute left-0 top-0 h-full rounded-full"
                        style={{
                          width: `${s !== null ? Math.min(100, (s / peak) * 100) : 0}%`,
                        }}
                      />
                    </span>
                  ) : null}
                </div>
              ))}
            </div>
          )
        })}
      </StandardCard>
    </section>
  )
}

// --------------------------------------------------------------------------
// AI insight templated card
// --------------------------------------------------------------------------

function InsightCard({ models }: { models: Model[] }) {
  const names = models.map((m) => m.name)
  const composites = models.map((m) => m.compositeScore ?? 0)
  const topIdx = composites.indexOf(Math.max(...composites))
  const top = models[topIdx]
  // Cheapest by output cost among those that have it.
  const withPricing = models
    .map((m, i) => ({ m, i, out: m.pricing?.outputPerMillionTokens ?? null }))
    .filter((x): x is { m: Model; i: number; out: number } => x.out !== null)
    .sort((a, b) => a.out - b.out)
  const cheapest = withPricing[0]

  const topBenchmark = top.benchmarkScores.slice().sort((a, b) => b.score - a.score)[0]
  const benchmarkLabel = topBenchmark
    ? BENCHMARK_META[topBenchmark.benchmark]?.title ?? topBenchmark.benchmark
    : null

  const commercialCount = models.filter(
    (m) => m.accessType === "commercial-api"
  ).length

  return (
    <HeroCard className="p-8">
      <Badge variant="default" className="gap-1.5">
        <Sparkles className="size-3" aria-hidden="true" />
        AI Summary
      </Badge>
      <h3 className="text-h4 mt-4 font-semibold tracking-tight">
        What&apos;s the difference?
      </h3>
      <div className="prose mt-3 max-w-3xl">
        <p className="text-secondary text-body leading-relaxed">
          Comparing{" "}
          <span className="text-primary font-medium">
            {joinList(names)}
          </span>
          .{" "}
          {typeof top.compositeScore === "number" ? (
            <>
              <span className="text-primary font-medium">{top.name}</span>{" "}
              leads on composite score at{" "}
              <span className="text-accent font-mono">
                {top.compositeScore.toFixed(1)}
              </span>
              {topBenchmark
                ? `, helped by strong ${benchmarkLabel} performance.`
                : "."}
            </>
          ) : (
            "No composite scores recorded for these models."
          )}
        </p>
        <p className="text-secondary text-body mt-3 leading-relaxed">
          {cheapest ? (
            <>
              <span className="text-primary font-medium">
                {cheapest.m.name}
              </span>{" "}
              is the most cost-effective option at{" "}
              <span className="text-accent font-mono">
                ${cheapest.out.toFixed(2)}/M output tokens
              </span>
              {top.slug !== cheapest.m.slug &&
              typeof top.compositeScore === "number" &&
              typeof cheapest.m.compositeScore === "number"
                ? ` — that's ${Math.max(0, top.compositeScore - cheapest.m.compositeScore).toFixed(1)} composite points behind ${top.name} for substantially lower per-token cost.`
                : "."}
            </>
          ) : commercialCount === 0 ? (
            "All models in this comparison are open-weights — running costs depend entirely on your inference infrastructure."
          ) : (
            "Pricing is mixed; check the table below for per-provider rates."
          )}
        </p>
        <p className="text-secondary text-body mt-3 leading-relaxed">
          {pickClosingLine(models)}
        </p>
      </div>
    </HeroCard>
  )
}

function pickClosingLine(models: Model[]): string {
  const distinctAccess = new Set(models.map((m) => m.accessType)).size
  if (distinctAccess > 1) {
    return "These models span different access types — verify license terms before committing to a production deployment, especially if any are non-commercial."
  }
  const distinctOrgs = new Set(
    models.map((m) => m.organization).filter(Boolean)
  ).size
  if (distinctOrgs > 1) {
    return "Different vendors, different release cadences — context windows and pricing can move quickly. Re-check the model detail pages before signing contracts."
  }
  return "All models here are from the same organization — differences will be more about scale and recency than philosophy."
}

// --------------------------------------------------------------------------
// Helpers
// --------------------------------------------------------------------------

function humanParams(n?: number): string {
  if (!n) return "—"
  if (n >= 1e12) return `${(n / 1e12).toFixed(1)}T`
  if (n >= 1e9) return `${(n / 1e9).toFixed(0)}B`
  if (n >= 1e6) return `${(n / 1e6).toFixed(0)}M`
  return formatNumber(n)
}

function humanContext(n?: number): string {
  if (!n) return "—"
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(0)}M`
  if (n >= 1_000) return `${Math.round(n / 1000)}K`
  return String(n)
}

function fmtPrice(v: number | null | undefined): string {
  if (v === null || v === undefined) return "—"
  if (v === 0) return "Free"
  if (v < 0.01) return `$${v.toFixed(4)}`
  return `$${v.toFixed(2)}`
}

function joinList(items: string[]): string {
  if (items.length === 0) return ""
  if (items.length === 1) return items[0]
  if (items.length === 2) return `${items[0]} and ${items[1]}`
  return `${items.slice(0, -1).join(", ")}, and ${items[items.length - 1]}`
}

