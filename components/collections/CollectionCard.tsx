import Link from "next/link"

import { Badge } from "@/components/ui/badge"
import { gradientForId } from "@/lib/collection-gradients"
import type { Collection } from "@/lib/types"
import { cn } from "@/lib/utils"

interface CollectionCardProps {
  collection: Collection
  className?: string
}

export function CollectionCard({ collection, className }: CollectionCardProps) {
  return (
    <Link
      href={`/collections/${collection.slug}`}
      className={cn(
        "group block transition-transform duration-150 hover:-translate-y-0.5 motion-reduce:hover:translate-y-0",
        className
      )}
    >
      <article className="bg-elevated border-subtle group-hover:border-strong relative h-full overflow-hidden rounded-xl border transition-colors">
        <div
          className="h-32 w-full"
          style={{ background: gradientForId(collection.id) }}
          aria-hidden="true"
        />
        <div className="p-5">
          <h3 className="text-h4 font-semibold tracking-tight">
            {collection.title}
          </h3>
          <p className="text-secondary text-caption mt-2 line-clamp-2">
            {collection.description}
          </p>
          <div className="mt-4 flex items-center justify-between gap-2">
            <span className="text-tertiary text-caption font-mono">
              by {collection.curator.name}
            </span>
            <span className="inline-flex items-center gap-2">
              <Badge variant="neutral">{collection.tag}</Badge>
              <span className="text-tertiary text-micro font-mono">
                {collection.datasetSlugs.length} datasets
              </span>
            </span>
          </div>
        </div>
      </article>
    </Link>
  )
}
