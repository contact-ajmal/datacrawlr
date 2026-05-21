import { ModelCardSkeleton } from "@/components/models/ModelCard"
import { Shimmer } from "@/components/shared/Shimmer"

export default function ModelsLoading() {
  return (
    <main id="main" className="mx-auto max-w-7xl px-6 pb-24">
      {/* Hero band */}
      <section className="py-16">
        <Shimmer className="h-3 w-32 rounded" />
        <Shimmer className="mt-4 h-12 w-2/3 rounded-md" />
        <Shimmer className="mt-4 h-5 w-4/5 rounded-md" />
        <div className="mt-10 flex flex-wrap gap-x-12 gap-y-4">
          {Array.from({ length: 4 }).map((_, i) => (
            <div key={i}>
              <Shimmer className="h-8 w-20 rounded-md" />
              <Shimmer className="mt-1 h-3 w-28 rounded-md" />
            </div>
          ))}
        </div>
      </section>

      {/* Quick-link strip */}
      <div className="border-subtle mb-10 -mx-6 border-y px-6 py-4">
        <div className="flex items-center gap-2 overflow-hidden">
          {Array.from({ length: 6 }).map((_, i) => (
            <Shimmer key={i} className="h-7 w-32 rounded-full" />
          ))}
        </div>
      </div>

      {/* Two-pane layout */}
      <div className="grid grid-cols-1 gap-8 lg:grid-cols-12">
        <aside className="hidden lg:col-span-3 lg:block">
          <div className="space-y-4">
            {Array.from({ length: 6 }).map((_, i) => (
              <div key={i}>
                <Shimmer className="h-3 w-24" />
                <div className="mt-2 space-y-1.5">
                  <Shimmer className="h-3 w-32" />
                  <Shimmer className="h-3 w-28" />
                  <Shimmer className="h-3 w-30" />
                </div>
              </div>
            ))}
          </div>
        </aside>

        <section className="lg:col-span-9">
          <div className="mb-4 flex items-center justify-between">
            <Shimmer className="h-4 w-40" />
            <Shimmer className="h-8 w-40 rounded-md" />
          </div>
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            {Array.from({ length: 6 }).map((_, i) => (
              <ModelCardSkeleton key={i} />
            ))}
          </div>
        </section>
      </div>
    </main>
  )
}
