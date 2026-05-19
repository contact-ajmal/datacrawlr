import Link from "next/link"
import { Compass, FolderSearch } from "lucide-react"

import { EmptyState } from "@/components/shared/EmptyState"
import { Button } from "@/components/ui/button"

export default function CollectionNotFound() {
  return (
    <main id="main" className="mx-auto max-w-4xl px-6 pb-24">
      <EmptyState
        icon={FolderSearch}
        title="That collection doesn't exist"
        description="Either it was renamed, never published, or the slug in the link is wrong. The catalog of curated collections lives back at /collections."
        actions={
          <>
            <Button asChild variant="secondary">
              <Link href="/collections">All collections</Link>
            </Button>
            <Button asChild>
              <Link href="/">
                <Compass className="size-4" aria-hidden="true" />
                Browse trending
              </Link>
            </Button>
          </>
        }
        className="mt-24"
      />
    </main>
  )
}
