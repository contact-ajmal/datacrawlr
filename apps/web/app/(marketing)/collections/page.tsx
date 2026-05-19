import type { Metadata } from "next"

import { CollectionCard } from "@/components/collections/CollectionCard"
import { getCollections } from "@/lib/data"

export const metadata: Metadata = {
  title: "Collections",
  description:
    "Hand-picked dataset collections by ML engineers with a real track record.",
  openGraph: {
    title: "Collections · Datacrawlr",
    description:
      "Hand-picked dataset collections by ML engineers with a real track record.",
  },
}

export default async function CollectionsIndexPage() {
  // The /v1/collections endpoint can be unavailable (missing migration, API
  // restart, etc). Fall back to an empty list so the marketing chrome still
  // renders instead of dropping the user into the route error boundary.
  const collections = await getCollections().catch(() => [])
  return (
    <main id="main">
      <header className="border-subtle border-b py-20">
        <div className="mx-auto max-w-7xl px-4 md:px-6">
          <p className="text-tertiary text-micro font-medium uppercase tracking-[0.2em]">
            Collections
          </p>
          <h1
            className="mt-6 max-w-3xl font-semibold tracking-tight"
            style={{
              fontSize: "clamp(2.5rem, 5vw, 4.5rem)",
              lineHeight: 1.1,
              letterSpacing: "-0.02em",
            }}
          >
            Curated by people who&apos;ve used these.
          </h1>
          <p className="text-secondary text-lead mt-6 max-w-2xl">
            Each collection is hand-picked by an ML engineer with a real track
            record. We don&apos;t index <em>at</em> the long tail; we curate{" "}
            <em>from</em> it.
          </p>
        </div>
      </header>

      <section className="mx-auto max-w-7xl px-4 py-16 md:px-6">
        {collections.length === 0 ? (
          <p className="text-tertiary text-body text-center">
            No collections published yet. Check back soon.
          </p>
        ) : (
          <div className="grid grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-3">
            {collections.map((c) => (
              <CollectionCard key={c.id} collection={c} />
            ))}
          </div>
        )}
      </section>
    </main>
  )
}
