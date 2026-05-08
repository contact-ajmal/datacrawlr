import {
  AISummarySkeleton,
  DatasetHeroSkeleton,
  DatasetMetricsSkeleton,
  DatasetRailSkeleton,
} from "@/components/shared/LoadingSkeleton"

export default function DatasetLoading() {
  return (
    <>
      <DatasetHeroSkeleton />
      <div className="mx-auto max-w-7xl px-4 pb-24 pt-8 md:px-6">
        <div className="grid grid-cols-1 gap-8 lg:grid-cols-12">
          <main className="lg:col-span-8">
            <AISummarySkeleton />
            <DatasetMetricsSkeleton />
          </main>
          <div className="lg:col-span-4">
            <DatasetRailSkeleton />
          </div>
        </div>
      </div>
    </>
  )
}
