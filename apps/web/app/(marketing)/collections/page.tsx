import type { Metadata } from "next"
import Link from "next/link"
import { Briefcase, Clock, FolderSearch, Lightbulb } from "lucide-react"

import { CollectionCard } from "@/components/collections/CollectionCard"
import { CollectionFilterStrip } from "@/components/collections/CollectionFilterStrip"
import { HeroCard, WhisperCard } from "@/components/shared/Cards"
import { EmptyState } from "@/components/shared/EmptyState"
import { Button } from "@/components/ui/button"
import {
  type CollectionListFilters,
  getCollectionFacets,
  getCollections,
} from "@/lib/data"

export const metadata: Metadata = {
  title: "Collections",
  description:
    "Hand-picked dataset collections organized by function, industry, and curator — starting points when you know roughly what you need.",
  openGraph: {
    title: "Collections · Datacrawlr",
    description:
      "Hand-picked dataset collections organized by function, industry, and curator.",
  },
}

interface CollectionsPageProps {
  searchParams: Promise<{
    function?: string
    industry?: string
    audience?: string
    freshness?: string
  }>
}

export default async function CollectionsIndexPage({
  searchParams,
}: CollectionsPageProps) {
  const params = await searchParams
  const filters: CollectionListFilters = {
    function: params.function,
    industry: params.industry,
    audience: params.audience,
    freshness: params.freshness,
  }

  // Either endpoint can be unavailable (missing migration, API
  // restart, etc). Falling back to empty lists keeps the marketing
  // chrome rendering instead of dropping the user into the error
  // boundary.
  const [collections, facets] = await Promise.all([
    getCollections(filters).catch(() => []),
    getCollectionFacets().catch(() => ({
      functions: [],
      industries: [],
      freshness: [],
    })),
  ])

  const hasActiveFilters = Boolean(
    filters.function ||
      filters.industry ||
      filters.audience ||
      filters.freshness
  )

  return (
    <main id="main" className="mx-auto max-w-7xl px-4 pb-24 md:px-6">
      {/* --- Hero band --- */}
      <header className="py-16">
        <p className="text-tertiary text-micro font-medium uppercase tracking-[0.2em]">
          Curated collections
        </p>
        <h1
          className="mt-6 max-w-3xl font-semibold tracking-tight"
          style={{
            fontSize: "clamp(2.5rem, 5vw, 4.5rem)",
            lineHeight: 1.1,
            letterSpacing: "-0.02em",
          }}
        >
          Datasets, grouped by purpose.
        </h1>
        <p className="text-secondary text-lead mt-4 max-w-3xl">
          Collections are hand-curated bundles of datasets that solve a
          specific problem, serve a specific industry, or share a property
          worth knowing about. Use them as starting points when you know
          roughly what you need but don&apos;t know exactly which dataset.
        </p>
      </header>

      {/* --- Contextual explainer --- */}
      <section className="mb-12 grid grid-cols-1 gap-4 md:grid-cols-3">
        <WhisperCard>
          <div className="flex items-start gap-3">
            <Lightbulb
              className="text-accent mt-0.5 size-5 shrink-0"
              aria-hidden="true"
            />
            <div>
              <h2 className="text-h5 font-semibold">Browse by function</h2>
              <p className="text-secondary text-caption mt-1">
                Find collections grouped by what they&apos;re for: fine-tuning,
                evaluation, benchmarking, pretraining.
              </p>
            </div>
          </div>
        </WhisperCard>
        <WhisperCard>
          <div className="flex items-start gap-3">
            <Briefcase
              className="text-accent mt-0.5 size-5 shrink-0"
              aria-hidden="true"
            />
            <div>
              <h2 className="text-h5 font-semibold">Browse by industry</h2>
              <p className="text-secondary text-caption mt-1">
                Industry-specific bundles for healthcare, finance, retail,
                climate, and more.
              </p>
            </div>
          </div>
        </WhisperCard>
        <WhisperCard>
          <div className="flex items-start gap-3">
            <Clock
              className="text-accent mt-0.5 size-5 shrink-0"
              aria-hidden="true"
            />
            <div>
              <h2 className="text-h5 font-semibold">Or browse by freshness</h2>
              <p className="text-secondary text-caption mt-1">
                Recently curated picks and updated bundles, refreshed within
                the last 30 days.
              </p>
            </div>
          </div>
        </WhisperCard>
      </section>

      {/* --- Sticky filter strip --- */}
      <CollectionFilterStrip
        functions={facets.functions}
        industries={facets.industries}
        freshness={facets.freshness}
      />

      {/* --- Grid or empty state --- */}
      {collections.length === 0 ? (
        <EmptyState
          icon={FolderSearch}
          title="No collections match those filters"
          description={
            hasActiveFilters
              ? "Try widening the function or industry filters, or clear them entirely."
              : "No collections have been published yet. Check back soon."
          }
          actions={
            hasActiveFilters ? (
              <Button asChild variant="secondary">
                <Link href="/collections">Clear filters</Link>
              </Button>
            ) : null
          }
          className="mt-12"
        />
      ) : (
        <div className="mt-12 grid grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-3">
          {collections.map((c) => (
            <CollectionCard key={c.id} collection={c} />
          ))}
        </div>
      )}

      {/* --- Bottom callout --- */}
      <section className="mt-20">
        <HeroCard className="text-center">
          <h2 className="text-h3 font-semibold tracking-tight">
            Want a collection that doesn&apos;t exist yet?
          </h2>
          <p className="text-secondary text-body mx-auto mt-3 max-w-2xl">
            Collections live or die on the curator&apos;s taste. If you have a
            point of view on a slice of the dataset universe that&apos;s
            underserved, open an issue with the picks and a note — we ship
            the good ones with credit.
          </p>
          <div className="mt-6 flex flex-wrap justify-center gap-3">
            <Button asChild>
              <a
                href="https://github.com/anthropics/datacrawlr/issues/new?labels=collection-request&template=collection.md"
                target="_blank"
                rel="noopener noreferrer"
              >
                Open an issue
              </a>
            </Button>
          </div>
        </HeroCard>
      </section>
    </main>
  )
}
