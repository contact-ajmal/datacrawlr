import { SearchResultSkeleton } from "@/components/shared/LoadingSkeleton"
import { Shimmer } from "@/components/shared/Shimmer"

export default function SearchLoading() {
  return (
    <>
      <div className="bg-base/90 border-subtle sticky top-[52px] z-40 border-b backdrop-blur-md md:top-14">
        <div className="mx-auto flex max-w-7xl flex-col gap-3 px-4 py-4 md:px-6">
          <Shimmer className="h-11 w-full rounded-md" />
          <div className="flex items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <Shimmer className="h-4 w-40" />
              <Shimmer className="h-5 w-20 rounded-full" />
            </div>
            <Shimmer className="h-8 w-28 rounded-md" />
          </div>
        </div>
      </div>
      <div className="mx-auto max-w-7xl px-4 py-8 md:px-6">
        <div className="grid grid-cols-1 gap-8 md:grid-cols-12">
          <aside className="hidden md:col-span-3 md:block">
            <div className="bg-elevated border-subtle space-y-5 rounded-lg border p-5">
              {[0, 1, 2, 3].map((i) => (
                <div key={i}>
                  <Shimmer className="h-3 w-24" />
                  <div className="mt-3 space-y-2">
                    <Shimmer className="h-4 w-full" />
                    <Shimmer className="h-4 w-4/5" />
                    <Shimmer className="h-4 w-3/4" />
                  </div>
                </div>
              ))}
            </div>
          </aside>
          <section className="md:col-span-9 space-y-4">
            {Array.from({ length: 5 }).map((_, i) => (
              <SearchResultSkeleton key={i} />
            ))}
          </section>
        </div>
      </div>
    </>
  )
}
