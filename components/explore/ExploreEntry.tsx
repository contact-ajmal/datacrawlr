"use client"

import dynamic from "next/dynamic"

const ExploreClient = dynamic(
  () =>
    import("@/components/explore/ExploreClient").then(
      (m) => m.ExploreClient
    ),
  {
    ssr: false,
    loading: () => (
      <div className="text-tertiary text-caption flex h-[calc(100vh-56px)] items-center justify-center">
        Loading constellation…
      </div>
    ),
  }
)

export function ExploreEntry() {
  return <ExploreClient />
}
