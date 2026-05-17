"use client"

import { ErrorState } from "@/components/shared/ErrorState"

export default function ExploreError({
  error,
  reset,
}: {
  error: Error & { digest?: string }
  reset: () => void
}) {
  return (
    <ErrorState
      title="Explore failed to load"
      description={
        error.message ||
        "We couldn't fetch the graph. Try again in a moment."
      }
      onRetry={reset}
    />
  )
}
