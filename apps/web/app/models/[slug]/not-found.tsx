import Link from "next/link"
import { Bot, Compass } from "lucide-react"

import { EmptyState } from "@/components/shared/EmptyState"
import { Button } from "@/components/ui/button"

export default function ModelNotFound() {
  return (
    <main id="main" className="mx-auto max-w-4xl px-6 pb-24">
      <EmptyState
        icon={Bot}
        title="That model isn't in the index"
        description="It may have been renamed, deprecated, or never published — or the URL is wrong. Browse the full directory at /models."
        actions={
          <>
            <Button asChild variant="secondary">
              <Link href="/models">All models</Link>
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
