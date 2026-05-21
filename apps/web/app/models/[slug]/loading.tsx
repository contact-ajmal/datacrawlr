import { Shimmer } from "@/components/shared/Shimmer"

export default function ModelDetailLoading() {
  return (
    <div className="mx-auto max-w-7xl px-4 pb-24 md:px-6">
      {/* Hero */}
      <section className="border-subtle border-b py-12">
        <Shimmer className="h-3 w-40 rounded" />
        <div className="mt-6 flex flex-col items-start justify-between gap-8 md:flex-row">
          <div className="flex-1">
            <div className="flex items-center gap-2">
              <Shimmer className="size-7 rounded-full" />
              <Shimmer className="h-4 w-32" />
              <Shimmer className="h-5 w-24 rounded-full" />
            </div>
            <Shimmer className="mt-4 h-12 w-2/3 rounded-md" />
            <div className="mt-3 flex flex-wrap gap-2">
              {Array.from({ length: 4 }).map((_, i) => (
                <Shimmer key={i} className="h-5 w-24 rounded-full" />
              ))}
            </div>
            <Shimmer className="mt-6 h-4 w-4/5 rounded-md" />
          </div>
          <div className="flex flex-col items-end gap-3">
            <div className="flex gap-2">
              <Shimmer className="h-8 w-16 rounded-md" />
              <Shimmer className="h-8 w-16 rounded-md" />
              <Shimmer className="h-8 w-28 rounded-md" />
            </div>
            <Shimmer className="h-20 w-40 rounded-xl" />
          </div>
        </div>
      </section>

      {/* Tabs + content */}
      <div className="grid grid-cols-1 gap-8 pt-8 lg:grid-cols-12">
        <div className="lg:col-span-8">
          <div className="border-subtle flex h-12 items-end gap-2 border-b">
            {Array.from({ length: 6 }).map((_, i) => (
              <Shimmer key={i} className="h-7 w-24 rounded-md" />
            ))}
          </div>
          <div className="space-y-4 pt-8">
            <Shimmer className="h-32 w-full rounded-xl" />
            <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
              {Array.from({ length: 4 }).map((_, i) => (
                <Shimmer key={i} className="h-24 rounded-xl" />
              ))}
            </div>
            <Shimmer className="h-40 w-full rounded-xl" />
          </div>
        </div>
        <div className="space-y-4 lg:col-span-4">
          {Array.from({ length: 4 }).map((_, i) => (
            <Shimmer key={i} className="h-44 w-full rounded-xl" />
          ))}
        </div>
      </div>
    </div>
  )
}
