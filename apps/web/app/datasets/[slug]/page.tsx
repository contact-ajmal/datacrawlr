import type { Metadata } from "next"
import { notFound } from "next/navigation"

import { DatasetDetailClient } from "@/components/dataset/DatasetDetailClient"
import { DatasetHero } from "@/components/dataset/DatasetHero"
import { DatasetWarnings } from "@/components/dataset/DatasetWarnings"
import { HistoryRecorder } from "@/components/dataset/HistoryRecorder"
import { PageTransition } from "@/components/motion/PageTransition"
import {
  getDatasetBySlug,
  getModelsTrainedOnDataset,
  getRelatedDatasets,
  getTrendingDatasets,
} from "@/lib/data"

// Re-render the cached HTML on demand at most once per hour. Slugs not in
// `generateStaticParams` are rendered on first request and then cached for
// the same window — classic ISR.
export const revalidate = 3600

interface DatasetPageProps {
  params: Promise<{ slug: string }>
}

export async function generateStaticParams() {
  // Pre-render the top-N most popular slugs at build time so the marquee
  // detail pages are statically served. Less popular pages fall through to
  // on-demand ISR. If the backend is unreachable during build (CI without
  // the API up), skip prerendering rather than failing the build.
  try {
    const trending = await getTrendingDatasets(1000)
    return trending.map((d) => ({ slug: d.slug }))
  } catch {
    return []
  }
}

export async function generateMetadata({
  params,
}: DatasetPageProps): Promise<Metadata> {
  const { slug } = await params
  const dataset = await getDatasetBySlug(slug)
  if (!dataset) {
    return { title: "Dataset not found" }
  }
  const ogImage = `/api/og?slug=${encodeURIComponent(slug)}`
  return {
    title: dataset.name,
    description: dataset.description,
    openGraph: {
      title: `${dataset.name} · Datacrawlr`,
      description: dataset.description,
      images: [
        {
          url: ogImage,
          width: 1200,
          height: 630,
          alt: `${dataset.name} on Datacrawlr`,
        },
      ],
    },
    twitter: {
      card: "summary_large_image",
      title: `${dataset.name} · Datacrawlr`,
      description: dataset.description,
      images: [ogImage],
    },
  }
}

export default async function DatasetPage({ params }: DatasetPageProps) {
  const { slug } = await params
  const dataset = await getDatasetBySlug(slug)
  if (!dataset) notFound()

  // Surface the model-side of the graph: which models report training on
  // this dataset. The backend will eventually return this as `trainedBy`
  // on the dataset payload — until then we enrich here so the client
  // tree treats the field as authoritative.
  const [related, trainedBy] = await Promise.all([
    getRelatedDatasets(slug, 3),
    getModelsTrainedOnDataset(slug, 12).catch(() => []),
  ])

  const enriched = {
    ...dataset,
    trainedBy: dataset.trainedBy ?? trainedBy,
  }

  return (
    <PageTransition>
      <HistoryRecorder slug={dataset.slug} />
      <DatasetHero dataset={enriched} />
      <DatasetWarnings warnings={enriched.warnings} />
      <DatasetDetailClient dataset={enriched} related={related} />
    </PageTransition>
  )
}
