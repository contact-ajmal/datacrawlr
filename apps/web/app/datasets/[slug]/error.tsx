"use client"

import { ErrorState } from "@/components/shared/ErrorState"

export default function DatasetError({
  error,
  reset,
}: {
  error: Error & { digest?: string }
  reset: () => void
}) {
  return (
    <ErrorState
      title="Couldn't load this dataset"
      description={
        error.message ||
        "Something went wrong while fetching this dataset. Try again."
      }
      onRetry={reset}
    />
  )
}
