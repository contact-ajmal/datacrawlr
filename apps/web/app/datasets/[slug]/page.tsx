import type { Metadata } from "next"
import { notFound } from "next/navigation"

import { DatasetDetailClient } from "@/components/dataset/DatasetDetailClient"
import { DatasetHero } from "@/components/dataset/DatasetHero"
import { DatasetWarnings } from "@/components/dataset/DatasetWarnings"
import { HistoryRecorder } from "@/components/dataset/HistoryRecorder"
import { PageTransition } from "@/components/motion/PageTransition"
import { getDatasetBySlug, getRelatedDatasets } from "@/lib/data"
import { datasets as mockDatasets } from "@/lib/mock-data"

interface DatasetPageProps {
  params: Promise<{ slug: string }>
}

export function generateStaticParams() {
  // Only pre-render mock slugs when running against fixtures. In API mode the
  // dataset universe is much larger and not known at build time — let Next.js
  // render those routes on demand.
  if (process.env.NEXT_PUBLIC_USE_MOCK_DATA === "true") {
    return mockDatasets.map((d) => ({ slug: d.slug }))
  }
  return []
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

  const related = await getRelatedDatasets(slug, 3)

  return (
    <PageTransition>
      <HistoryRecorder slug={dataset.slug} />
      <DatasetHero dataset={dataset} />
      <DatasetWarnings warnings={dataset.warnings} />
      <DatasetDetailClient dataset={dataset} related={related} />
    </PageTransition>
  )
}
