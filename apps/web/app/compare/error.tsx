"use client"

import { ErrorState } from "@/components/shared/ErrorState"

export default function CompareError({
  error,
  reset,
}: {
  error: Error & { digest?: string }
  reset: () => void
}) {
  return (
    <ErrorState
      title="Comparison unavailable"
      description={
        error.message ||
        "We couldn't load these datasets for side-by-side. Try again."
      }
      onRetry={reset}
    />
  )
}
