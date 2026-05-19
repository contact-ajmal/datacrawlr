import type { Metadata } from "next"
import { notFound } from "next/navigation"

import { CuratorPill } from "@/components/collections/CuratorPill"
import { CuratorRail } from "@/components/collections/CuratorRail"
import { NumberedDatasetItem } from "@/components/collections/NumberedDatasetItem"
import { MarkdownBlock } from "@/components/dataset/MarkdownBlock"
import {
  collections,
  getCollectionBySlug,
  getCollectionsByCurator,
  getDatasetBySlug,
} from "@/lib/data"
import { gradientForId } from "@/lib/collection-gradients"
import type { Dataset } from "@/lib/types"
import { formatRelativeTime } from "@/lib/utils"

interface CollectionPageProps {
  params: Promise<{ slug: string }>
}

export function generateStaticParams() {
  return collections.map((c) => ({ slug: c.slug }))
}

export async function generateMetadata({
  params,
}: CollectionPageProps): Promise<Metadata> {
  const { slug } = await params
  const c = await getCollectionBySlug(slug).catch(() => null)
  if (!c) return { title: "Collection not found" }
  return {
    title: c.title,
    description: c.description,
    openGraph: {
      title: `${c.title} · Datacrawlr`,
      description: c.description,
    },
  }
}

export default async function CollectionPage({ params }: CollectionPageProps) {
  const { slug } = await params
  // 5xx from the collections endpoint → treat like not-found rather than
  // bouncing the user into the route error boundary.
  const collection = await getCollectionBySlug(slug).catch(() => null)
  if (!collection) notFound()

  // Tolerate per-dataset fetch failures so a single missing slug (or an
  // unreachable backend at build time) doesn't take the whole page down.
  // ISR will pick up the rest on the next revalidation.
  const datasets: Dataset[] = (
    await Promise.all(
      collection.datasetSlugs.map((s) =>
        getDatasetBySlug(s).catch(() => null)
      )
    )
  ).filter((d): d is Dataset => d !== null)

  const related = await getCollectionsByCurator(
    collection.curator.id,
    collection.slug
  ).catch(() => [])

  return (
    <main id="main">
      <header className="relative overflow-hidden">
        <div
          aria-hidden="true"
          className="absolute inset-0 opacity-30"
          style={{ background: gradientForId(collection.id) }}
        />
        <div className="relative">
          <div className="mx-auto max-w-7xl px-4 py-20 md:px-6">
            <p className="text-tertiary text-micro font-medium uppercase tracking-[0.2em]">
              {collection.tag} · Collection
            </p>
            <h1
              className="mt-6 max-w-4xl font-semibold tracking-tight"
              style={{
                fontSize: "clamp(2.5rem, 5.5vw, 5rem)",
                lineHeight: 1.05,
                letterSpacing: "-0.02em",
              }}
            >
              {collection.title}
            </h1>
            <p className="text-secondary text-lead mt-5 max-w-2xl">
              {collection.description}
            </p>
            <div className="mt-6">
              <CuratorPill
                curator={collection.curator}
                meta={`updated ${formatRelativeTime(collection.updatedAt)} · ${datasets.length} datasets`}
              />
            </div>
          </div>
        </div>
      </header>

      <div className="mx-auto max-w-7xl px-4 pb-24 pt-12 md:px-6">
        <div className="grid grid-cols-1 gap-12 lg:grid-cols-12">
          <div className="lg:col-span-8">
            <section>
              <MarkdownBlock content={collection.note} />
            </section>

            <section className="mt-12">
              <h2 className="text-h3 mb-6 font-semibold tracking-tight">
                The list
              </h2>
              <ol className="space-y-6">
                {datasets.map((d, i) => (
                  <NumberedDatasetItem key={d.id} dataset={d} index={i} />
                ))}
              </ol>
            </section>
          </div>

          <div className="lg:col-span-4">
            <CuratorRail curator={collection.curator} related={related} />
          </div>
        </div>
      </div>
    </main>
  )
}
