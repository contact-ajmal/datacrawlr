import {
  DatasetCardSkeleton,
} from "@/components/shared/LoadingSkeleton"
import { Shimmer } from "@/components/shared/Shimmer"

export default function ExploreLoading() {
  return (
    <main className="bg-base">
      <div className="mx-auto max-w-7xl px-6 pb-24">
        {/* Hero band */}
        <section className="py-16">
          <Shimmer className="h-3 w-24 rounded" />
          <Shimmer className="mt-4 h-12 w-2/3 rounded-md" />
          <Shimmer className="mt-4 h-5 w-4/5 rounded-md" />
          <div className="mt-8 flex flex-wrap gap-x-12 gap-y-4">
            {Array.from({ length: 4 }).map((_, i) => (
              <div key={i}>
                <Shimmer className="h-8 w-20 rounded-md" />
                <Shimmer className="mt-1 h-3 w-24 rounded-md" />
              </div>
            ))}
          </div>
        </section>

        {/* Tab strip */}
        <div className="border-subtle -mx-6 border-b px-6">
          <div className="flex h-12 items-end gap-2">
            {Array.from({ length: 6 }).map((_, i) => (
              <Shimmer key={i} className="h-7 w-24 rounded-full" />
            ))}
          </div>
        </div>

        {/* Three content blocks */}
        <div className="pt-12 space-y-16">
          <section>
            <Shimmer className="h-8 w-48 rounded-md" />
            <Shimmer className="mt-2 h-4 w-72 rounded-md" />
            <div className="mt-8 grid grid-cols-2 gap-4 md:grid-cols-3 lg:grid-cols-4">
              {Array.from({ length: 6 }).map((_, i) => (
                <Shimmer key={i} className="h-32 w-full rounded-lg" />
              ))}
            </div>
          </section>

          <section>
            <Shimmer className="h-8 w-56 rounded-md" />
            <Shimmer className="mt-2 h-4 w-64 rounded-md" />
            <div className="mt-8 flex gap-4 overflow-hidden">
              {Array.from({ length: 4 }).map((_, i) => (
                <div key={i} className="w-80 shrink-0">
                  <DatasetCardSkeleton />
                </div>
              ))}
            </div>
          </section>

          <section>
            <Shimmer className="h-8 w-40 rounded-md" />
            <Shimmer className="mt-2 h-4 w-72 rounded-md" />
            <div className="mt-8 grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
              {Array.from({ length: 6 }).map((_, i) => (
                <DatasetCardSkeleton key={i} />
              ))}
            </div>
          </section>
        </div>
      </div>
    </main>
  )
}
