import Link from "next/link"
import { Cpu, Sparkles } from "lucide-react"

import { HeroCard } from "@/components/shared/Cards"
import { Badge } from "@/components/ui/badge"
import type { Model } from "@/lib/types"
import { formatNumber } from "@/lib/utils"

interface TopModelsRailProps {
  models: Model[]
}

/**
 * Temporary stub rail surfaced on the homepage while the real model
 * card design lands in M2.2. Pulls the top-4 by composite score from
 * the data layer.
 */
export function TopModelsRail({ models }: TopModelsRailProps) {
  return (
    <section className="bg-base py-16">
      <div className="mx-auto max-w-7xl px-6">
        <div className="flex items-center gap-2.5">
          <Sparkles className="text-accent size-4" aria-hidden="true" />
          <h2 className="text-h2 font-semibold tracking-tight">
            Top models this week
          </h2>
        </div>
        <p className="text-secondary text-caption mt-1">
          Highest-scoring frontier models across open and commercial tiers.
        </p>
        <div className="mt-8 grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-4">
          {models.length === 0 ? (
            <p className="text-tertiary text-caption">
              Model index is warming up — check back shortly.
            </p>
          ) : (
            models.map((m) => <ModelStubCard key={m.slug} model={m} />)
          )}
        </div>
        <div className="mt-6">
          <Link
            href="/models?sort=composite_score"
            className="text-accent text-caption hover:text-accent-hover underline-offset-4 hover:underline"
          >
            View the leaderboard →
          </Link>
        </div>
      </div>
    </section>
  )
}

function ModelStubCard({ model }: { model: Model }) {
  const params = model.parameters
  const paramLabel = params
    ? params >= 1e9
      ? `${(params / 1e9).toFixed(0)}B params`
      : `${formatNumber(params)} params`
    : null
  return (
    <Link
      href={`/models/${model.slug}`}
      className="block transition-transform duration-150 hover:-translate-y-0.5"
    >
      <HeroCard className="flex h-full flex-col">
        <div className="flex items-start justify-between gap-3">
          <Cpu className="text-accent size-5" aria-hidden="true" />
          {typeof model.compositeScore === "number" ? (
            <Badge variant="neutral" className="font-mono">
              {model.compositeScore.toFixed(0)}
            </Badge>
          ) : null}
        </div>
        <div className="text-primary text-h4 mt-4 font-semibold leading-tight">
          {model.name}
        </div>
        <div className="text-tertiary text-micro mt-1 font-mono">
          {model.organization ?? "—"}
        </div>
        <p className="text-secondary text-caption mt-3 line-clamp-2">
          {model.shortDescription}
        </p>
        <div className="text-tertiary text-micro mt-auto flex flex-wrap items-center gap-2 pt-4 font-mono">
          <span className="capitalize">
            {model.accessType.replace(/-/g, " ")}
          </span>
          {paramLabel ? (
            <>
              <span aria-hidden="true">·</span>
              <span>{paramLabel}</span>
            </>
          ) : null}
        </div>
      </HeroCard>
    </Link>
  )
}
