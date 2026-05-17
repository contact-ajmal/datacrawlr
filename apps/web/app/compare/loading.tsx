import { Shimmer } from "@/components/shared/Shimmer"

export default function CompareLoading() {
  return (
    <main className="mx-auto max-w-7xl px-4 py-12 md:px-6">
      <Shimmer className="h-8 w-48 rounded-md" />
      <div className="mt-8 grid grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-4">
        {Array.from({ length: 4 }).map((_, i) => (
          <div key={i} className="bg-elevated border-subtle rounded-lg border p-5">
            <Shimmer className="h-6 w-3/4 rounded-md" />
            <div className="mt-4 space-y-2">
              <Shimmer className="h-4 w-full" />
              <Shimmer className="h-4 w-5/6" />
              <Shimmer className="h-4 w-2/3" />
            </div>
            <div className="mt-6 space-y-2">
              <Shimmer className="h-3 w-1/2" />
              <Shimmer className="h-3 w-1/3" />
            </div>
          </div>
        ))}
      </div>
    </main>
  )
}
