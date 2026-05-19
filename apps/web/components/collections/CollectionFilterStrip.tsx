"use client"

import { useCallback, useMemo } from "react"
import { useRouter, useSearchParams } from "next/navigation"
import { Briefcase, Clock, Lightbulb, X } from "lucide-react"

import { Button } from "@/components/ui/button"
import { cn } from "@/lib/utils"

interface CollectionFilterStripProps {
  /** Distinct ``facets.function`` values across the corpus. */
  functions: string[]
  /** Distinct ``facets.industry`` values across the corpus. */
  industries: string[]
  /** Static freshness options (currently just "recently-updated"). */
  freshness: string[]
}

/**
 * Sticky horizontal pill bar that filters the /collections grid.
 *
 * State lives in the URL — every click pushes a new search-params
 * shape onto the route. The page is a Server Component so the
 * next render reads the new params, re-fetches the collections,
 * and the grid updates. Single-select per facet group; clicking an
 * already-active pill clears that facet.
 *
 * Layout: three labeled groups separated by short divider strokes
 * + a "Clear filters" link on the right. Scrolls horizontally on
 * narrow viewports rather than wrapping into multiple rows.
 */
export function CollectionFilterStrip({
  functions,
  industries,
  freshness,
}: CollectionFilterStripProps) {
  const router = useRouter()
  const searchParams = useSearchParams()

  const active = useMemo(
    () => ({
      function: searchParams.get("function") ?? "",
      industry: searchParams.get("industry") ?? "",
      freshness: searchParams.get("freshness") ?? "",
    }),
    [searchParams]
  )

  const anyActive = Boolean(
    active.function || active.industry || active.freshness
  )

  const setFacet = useCallback(
    (key: "function" | "industry" | "freshness", value: string) => {
      const params = new URLSearchParams(searchParams.toString())
      // Clicking the already-selected pill clears that facet — the
      // pill doubles as its own off switch.
      if (active[key] === value) params.delete(key)
      else params.set(key, value)
      const qs = params.toString()
      router.replace(`/collections${qs ? `?${qs}` : ""}`, { scroll: false })
    },
    [router, searchParams, active]
  )

  const clearAll = useCallback(() => {
    router.replace("/collections", { scroll: false })
  }, [router])

  return (
    <div
      className={cn(
        "bg-base/90 border-subtle sticky top-14 z-30 -mx-4 border-y px-4 py-3 backdrop-blur-md md:-mx-6 md:px-6"
      )}
    >
      <div
        className={cn(
          "scrollbar-thin flex items-center gap-3 overflow-x-auto md:flex-wrap md:overflow-visible"
        )}
      >
        <FacetGroup
          label="Function"
          icon={Lightbulb}
          options={functions}
          active={active.function}
          onSelect={(v) => setFacet("function", v)}
        />
        <Divider />
        <FacetGroup
          label="Industry"
          icon={Briefcase}
          options={industries}
          active={active.industry}
          onSelect={(v) => setFacet("industry", v)}
        />
        <Divider />
        <FacetGroup
          label="Freshness"
          icon={Clock}
          options={freshness}
          active={active.freshness}
          onSelect={(v) => setFacet("freshness", v)}
        />
        {anyActive ? (
          <Button
            variant="ghost"
            size="sm"
            onClick={clearAll}
            className="ml-auto shrink-0 gap-1"
          >
            <X className="size-3.5" aria-hidden="true" />
            Clear filters
          </Button>
        ) : null}
      </div>
    </div>
  )
}

interface FacetGroupProps {
  label: string
  icon: typeof Lightbulb
  options: string[]
  active: string
  onSelect: (value: string) => void
}

function FacetGroup({
  label,
  icon: Icon,
  options,
  active,
  onSelect,
}: FacetGroupProps) {
  if (options.length === 0) return null
  return (
    <div className="flex shrink-0 items-center gap-2">
      <span className="text-tertiary text-micro inline-flex items-center gap-1 font-medium uppercase tracking-wide">
        <Icon className="size-3.5" aria-hidden="true" />
        {label}
      </span>
      <div className="flex shrink-0 items-center gap-1.5">
        {options.map((opt) => (
          <Pill
            key={opt}
            active={active === opt}
            onClick={() => onSelect(opt)}
          >
            {_displayFacetValue(opt)}
          </Pill>
        ))}
      </div>
    </div>
  )
}

interface PillProps {
  active: boolean
  onClick: () => void
  children: React.ReactNode
}

function Pill({ active, onClick, children }: PillProps) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      className={cn(
        "inline-flex shrink-0 items-center rounded-full border px-3 py-1 text-caption font-medium transition-colors",
        "outline-none focus-visible:ring-2 focus-visible:ring-accent-glow",
        active
          ? "bg-accent/15 text-accent border-accent/40"
          : "bg-elevated text-secondary border-subtle hover:border-strong hover:text-default"
      )}
    >
      {children}
    </button>
  )
}

function Divider() {
  return (
    <span
      aria-hidden="true"
      className="bg-subtle hidden h-5 w-px shrink-0 md:inline-block"
    />
  )
}

/**
 * Turn a kebab-case facet value into a human label.
 *
 * The mock data uses kebab-case ("fine-tuning", "ml-engineers") so
 * the URLs stay clean; the UI shows them title-cased with spaces.
 */
function _displayFacetValue(v: string): string {
  if (v === "recently-updated") return "Recently updated"
  return v.replace(/-/g, " ").replace(/\b\w/g, (c) => c.toUpperCase())
}
