import { GraphSkeleton } from "@/components/shared/LoadingSkeleton"

export default function ExploreLoading() {
  return (
    <div className="bg-hero-gradient h-[calc(100vh-56px)]">
      <GraphSkeleton />
    </div>
  )
}
