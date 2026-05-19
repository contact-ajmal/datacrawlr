import type { Metadata } from "next"
import Link from "next/link"
import { notFound } from "next/navigation"
import { Quote } from "lucide-react"

import { CollectionCard } from "@/components/collections/CollectionCard"
import { CuratorPill } from "@/components/collections/CuratorPill"
import { DatasetCard } from "@/components/dataset/DatasetCard"
import { MarkdownBlock } from "@/components/dataset/MarkdownBlock"
import { HeroCard, WhisperCard } from "@/components/shared/Cards"
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar"
import { Badge } from "@/components/ui/badge"
import {
  getCollectionBySlug,
  getCollections,
  getDatasetBySlug,
} from "@/lib/data"
import { datasets as mockDatasets } from "@/lib/mock-data"
import { gradientFor } from "@/lib/gradients"
import type { Collection, Dataset } from "@/lib/types"
import { cn, formatRelativeTime } from "@/lib/utils"

interface CollectionPageProps {
  params: Promise<{ slug: string }>
}

export async function generateStaticParams() {
  const all = await getCollections().catch(() => [])
  return all.map((c) => ({ slug: c.slug }))
}

export async function generateMetadata({
  params,
}: CollectionPageProps): Promise<Metadata> {
  const { slug } = await params
  const c = await getCollectionBySlug(slug).catch(() => null)
  if (!c) return { title: "Collection not found" }
  return {
    title: `${c.title} — Datacrawlr Collection`,
    description: c.description,
    openGraph: {
      title: `${c.title} · Datacrawlr`,
      description: c.description,
    },
  }
}

export default async function CollectionPage({ params }: CollectionPageProps) {
  const { slug } = await params
  const collection = await getCollectionBySlug(slug).catch(() => null)
  if (!collection) notFound()

  // Resolve every slug. Tolerate per-row failure so a single missing
  // dataset doesn't bounce the user to the error boundary.
  const datasetEntries = collection.datasetEntries ?? []
  const noteBySlug = new Map(datasetEntries.map((e) => [e.slug, e.note]))
  // The curated mock collections reference mock dataset slugs that aren't
  // necessarily in the live catalog. We try the API first, then fall back
  // to the mock fixture for that slug — same shape, just sourced locally.
  const mockBySlug = new Map(mockDatasets.map((d) => [d.slug, d]))
  const datasets: Dataset[] = (
    await Promise.all(
      collection.datasetSlugs.map(async (s) => {
        const live = await getDatasetBySlug(s).catch(() => null)
        return live ?? mockBySlug.get(s) ?? null
      })
    )
  ).filter((d): d is Dataset => d !== null)

  // Find collections that share a function OR industry with this one for
  // both the right-rail "Related" card and the bottom CTA strip.
  const peers = (await getCollections().catch(() => []))
    .filter((c) => c.slug !== collection.slug)
    .map((c) => ({
      collection: c,
      score:
        (c.facets?.function && c.facets.function === collection.facets?.function
          ? 2
          : 0) +
        (c.facets?.industry && c.facets.industry === collection.facets?.industry
          ? 1
          : 0),
    }))
    .filter((p) => p.score > 0)
    .sort((a, b) => b.score - a.score)
  const related = peers.slice(0, 3).map((p) => p.collection)
  const more = peers.slice(0, 4).map((p) => p.collection)

  const curatorNoteSource =
    collection.curatorNote ?? collection.note ?? ""
  const cover = collection.coverGradient ?? gradientFor(collection.slug)

  const breadcrumbTrail =
    collection.facets?.industry ?? collection.facets?.function ?? collection.tag

  const datasetCount = datasets.length
  const licenseBlend = describeLicenseBlend(datasets)

  return (
    <main id="main" className="mx-auto max-w-6xl px-6 pb-24">
      {/* a. Breadcrumb */}
      <nav
        className="text-tertiary text-caption py-6"
        aria-label="Breadcrumb"
      >
        <ol className="flex flex-wrap items-center gap-1">
          <li>
            <Link
              href="/collections"
              className="hover:text-primary transition-colors"
            >
              Collections
            </Link>
          </li>
          {breadcrumbTrail ? (
            <>
              <li aria-hidden="true">/</li>
              <li className="capitalize">
                {breadcrumbTrail.replace(/-/g, " ")}
              </li>
            </>
          ) : null}
          <li aria-hidden="true">/</li>
          <li className="text-secondary truncate" aria-current="page">
            {collection.title}
          </li>
        </ol>
      </nav>

      {/* b. Magazine hero */}
      <section className="mx-auto max-w-3xl py-12 text-center">
        <div className="flex flex-wrap justify-center gap-2">
          {collection.facets?.function ? (
            <Badge variant="default" className="capitalize">
              {collection.facets.function.replace(/-/g, " ")}
            </Badge>
          ) : null}
          {collection.facets?.industry ? (
            <Badge variant="neutral" className="capitalize">
              {collection.facets.industry}
            </Badge>
          ) : null}
        </div>
        <h1
          className="mt-6 font-semibold tracking-tight"
          style={{
            fontSize: "clamp(2.5rem, 6vw, 5rem)",
            lineHeight: 1.05,
            letterSpacing: "-0.02em",
          }}
        >
          {collection.title}
        </h1>
        <p className="text-secondary text-lead mx-auto mt-6 max-w-2xl">
          {collection.description}
        </p>
        <div className="mt-8">
          <CuratorPill
            curator={collection.curator}
            meta={`${datasetCount} datasets · Updated ${formatRelativeTime(collection.updatedAt)}`}
          />
        </div>
      </section>

      {/* c. Cover visual */}
      <div
        aria-hidden="true"
        className="relative my-12 h-40 overflow-hidden rounded-2xl sm:h-56 md:h-64"
        style={{ background: cover }}
      >
        {/* Subtle radial highlight overlay so the cover doesn't read as a
            flat field of color. */}
        <div
          className="absolute inset-0"
          style={{
            background:
              "radial-gradient(circle at 75% 30%, rgba(94,234,212,0.18), transparent 55%)",
          }}
        />
        <div className="absolute bottom-5 left-6 flex items-end gap-3">
          <span className="border-subtle text-secondary inline-flex size-12 items-center justify-center rounded-full border bg-black/30 text-h4 font-mono backdrop-blur-sm">
            {curatorInitials(collection.curator.name)}
          </span>
          <span className="text-tertiary text-micro font-mono uppercase tracking-widest">
            Datacrawlr · Collection
          </span>
        </div>
      </div>

      {/* d. Two-column body */}
      <div className="grid grid-cols-1 gap-12 lg:grid-cols-[1fr_320px]">
        <article>
          {/* Section 1 — Curator note */}
          <section>
            <p className="text-tertiary text-micro font-mono uppercase tracking-widest">
              From the curator
            </p>
            <div
              className={cn(
                "prose prose-invert mt-4 max-w-none",
                // Drop-cap on the first <p>. Tailwind v4 supports compound
                // arbitrary variants, but to keep the rule readable we
                // hand-roll it in module CSS below if it doesn't render.
                "[&_p:first-of-type]:first-letter:float-left",
                "[&_p:first-of-type]:first-letter:mr-2",
                "[&_p:first-of-type]:first-letter:mt-1",
                "[&_p:first-of-type]:first-letter:text-[3.2em]",
                "[&_p:first-of-type]:first-letter:font-semibold",
                "[&_p:first-of-type]:first-letter:leading-none",
                "[&_p:first-of-type]:first-letter:text-accent"
              )}
            >
              <MarkdownBlock content={curatorNoteSource} />
            </div>
          </section>

          {/* Section 2 — Dataset list */}
          <section className="mt-16">
            <header className="mb-6 flex items-baseline justify-between gap-3">
              <h2 className="text-h3 font-semibold tracking-tight">
                The datasets
              </h2>
              <p className="text-tertiary text-micro font-mono uppercase tracking-widest">
                In curated order
              </p>
            </header>
            <ol className="flex flex-col">
              {datasets.length === 0 ? (
                <p className="text-tertiary text-caption">
                  Couldn&apos;t resolve any datasets in this collection
                  right now. Try again in a moment.
                </p>
              ) : (
                datasets.map((dataset, index) => (
                  <li
                    key={dataset.id}
                    className="border-subtle grid gap-6 border-b py-8 last:border-0 sm:grid-cols-[80px_1fr]"
                  >
                    <span
                      className="text-tertiary text-h2 select-none font-mono tabular-nums leading-none"
                      aria-hidden="true"
                    >
                      {String(index + 1).padStart(2, "0")}
                    </span>
                    <div className="min-w-0">
                      <DatasetCard dataset={dataset} />
                      {noteBySlug.get(dataset.slug) ? (
                        <p className="text-secondary text-caption mt-3 flex items-start gap-2 italic">
                          <Quote
                            className="text-accent mt-1 size-3.5 shrink-0"
                            aria-hidden="true"
                          />
                          <span>{noteBySlug.get(dataset.slug)}</span>
                        </p>
                      ) : null}
                    </div>
                  </li>
                ))
              )}
            </ol>
          </section>

          {/* Section 3 — Use this collection */}
          <section className="mt-20">
            <HeroCard className="p-8">
              <p className="text-tertiary text-micro font-mono uppercase tracking-widest">
                Use this collection
              </p>
              <div className="prose prose-invert mt-4 max-w-none">
                <p className="text-secondary text-body">
                  Open each dataset in a new tab to review its license.
                  Most of these are {licenseBlend} licensed; check each one
                  before committing to a build.
                </p>
                <p className="text-secondary text-body">
                  The recommended order is the order shown above. If
                  you&apos;re fine-tuning, start with{" "}
                  <strong className="text-primary">
                    {datasets[0]?.name ?? "the first dataset"}
                  </strong>{" "}
                  as your base; if benchmarking, the last entry on the
                  list usually gives the strongest signal.
                </p>
                <p className="text-secondary text-body">
                  Found a dataset that doesn&apos;t belong here, or one we
                  missed? Each Datacrawlr collection is a living document
                  — open an issue and we&apos;ll work it into the next
                  curation pass.
                </p>
              </div>
            </HeroCard>
          </section>
        </article>

        {/* Right rail */}
        <aside className="lg:sticky lg:top-32 lg:self-start lg:space-y-4">
          <RailCuratorCard collection={collection} />
          <RailMetadataCard collection={collection} datasetCount={datasetCount} />
          <RailRelatedCard related={related} />
        </aside>
      </div>

      {/* e. Bottom CTA */}
      {more.length > 0 ? (
        <section className="mt-20 text-center">
          <h2 className="text-h3 font-semibold tracking-tight">
            More collections
          </h2>
          <p className="text-tertiary text-caption mt-2">
            More slices of the catalog curated by people who&apos;ve used
            them.
          </p>
          <div className="mt-8 grid grid-cols-1 gap-6 text-left md:grid-cols-2 lg:grid-cols-4">
            {more.map((c) => (
              <CollectionCard key={c.id} collection={c} />
            ))}
          </div>
          <div className="mt-8">
            <Link
              href="/collections"
              className="text-accent text-caption hover:text-accent-hover underline-offset-4 hover:underline"
            >
              View all collections →
            </Link>
          </div>
        </section>
      ) : null}
    </main>
  )
}

// --------------------------------------------------------------------------
// Right-rail cards
// --------------------------------------------------------------------------

function RailCuratorCard({ collection }: { collection: Collection }) {
  const initials = curatorInitials(collection.curator.name)
  return (
    <WhisperCard>
      <div className="flex items-start gap-3">
        <Avatar className="size-12 shrink-0">
          {collection.curator.avatar ? (
            <AvatarImage
              src={collection.curator.avatar}
              alt={collection.curator.name}
            />
          ) : null}
          <AvatarFallback className="text-accent bg-elevated text-caption font-mono">
            {initials}
          </AvatarFallback>
        </Avatar>
        <div className="min-w-0">
          <div className="text-primary text-body font-semibold">
            {collection.curator.name}
          </div>
          {collection.curator.bio ? (
            <p className="text-secondary text-caption mt-1 line-clamp-3">
              {collection.curator.bio}
            </p>
          ) : null}
        </div>
      </div>
      <Link
        href={`/collections?curator=${encodeURIComponent(collection.curator.id)}`}
        className="text-accent text-caption hover:text-accent-hover mt-4 inline-block underline-offset-4 hover:underline"
      >
        More from this curator →
      </Link>
    </WhisperCard>
  )
}

function RailMetadataCard({
  collection,
  datasetCount,
}: {
  collection: Collection
  datasetCount: number
}) {
  const rows: { label: string; value: string }[] = [
    { label: "Function", value: collection.facets?.function ?? "—" },
    { label: "Industry", value: collection.facets?.industry ?? "General" },
    { label: "Audience", value: collection.facets?.audience ?? "—" },
    { label: "Datasets", value: String(datasetCount) },
    {
      label: "Created",
      value: new Date(collection.createdAt).toLocaleDateString(),
    },
    {
      label: "Updated",
      value: formatRelativeTime(collection.updatedAt),
    },
  ]
  return (
    <WhisperCard>
      <p className="text-tertiary text-micro font-medium uppercase tracking-widest">
        About this collection
      </p>
      <dl className="mt-4 flex flex-col gap-2 font-mono text-caption">
        {rows.map((row) => (
          <div
            key={row.label}
            className="flex items-center justify-between gap-3"
          >
            <dt className="text-tertiary">{row.label}</dt>
            <dd className="text-secondary truncate capitalize">
              {row.value.replace(/-/g, " ")}
            </dd>
          </div>
        ))}
      </dl>
    </WhisperCard>
  )
}

function RailRelatedCard({ related }: { related: Collection[] }) {
  if (related.length === 0) return null
  return (
    <WhisperCard>
      <p className="text-tertiary text-micro font-medium uppercase tracking-widest">
        Related collections
      </p>
      <ul className="mt-4 flex flex-col">
        {related.map((c) => (
          <li
            key={c.id}
            className="border-subtle border-b last:border-0"
          >
            <Link
              href={`/collections/${c.slug}`}
              className="hover:bg-elevated -mx-2 flex items-center justify-between gap-3 rounded-md px-2 py-2 transition-colors"
            >
              <span className="text-secondary text-caption min-w-0 flex-1 truncate font-medium">
                {c.title}
              </span>
              <span className="text-tertiary text-micro shrink-0 font-mono">
                {c.datasetSlugs.length}
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </WhisperCard>
  )
}

// --------------------------------------------------------------------------
// Helpers
// --------------------------------------------------------------------------

function curatorInitials(name: string): string {
  return (
    name
      .split(/\s+/)
      .filter(Boolean)
      .map((p) => p[0])
      .slice(0, 2)
      .join("")
      .toUpperCase() || "·"
  )
}

/**
 * Loose summary of how the collection's datasets are licensed, used in
 * the "Use this collection" paragraph. We don't need precision here —
 * just a tone-setting adjective the curator can override later.
 */
function describeLicenseBlend(datasets: Dataset[]): string {
  if (datasets.length === 0) return "mixed"
  const licenses = datasets
    .map((d) => d.license?.toLowerCase() ?? "")
    .filter(Boolean)
  if (licenses.length === 0) return "mixed"
  const permissive = licenses.filter((l) =>
    /mit|apache|bsd|cc-?by(?!-)|cc0|public domain/.test(l)
  ).length
  const ratio = permissive / licenses.length
  if (ratio >= 0.75) return "permissively"
  if (ratio >= 0.4) return "permissively-leaning"
  return "mixed"
}
