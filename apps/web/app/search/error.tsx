"use client"

import { ErrorState } from "@/components/shared/ErrorState"

export default function SearchError({
  error,
  reset,
}: {
  error: Error & { digest?: string }
  reset: () => void
}) {
  return (
    <ErrorState
      title="Search is unavailable"
      description={
        error.message ||
        "We couldn't reach the search index. Try again in a moment."
      }
      onRetry={reset}
    />
  )
}
