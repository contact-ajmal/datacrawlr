import Link from "next/link"

import { Badge } from "@/components/ui/badge"
import { gradientForId } from "@/lib/collection-gradients"
import type { Collection } from "@/lib/types"
import { cn } from "@/lib/utils"

interface CollectionCardProps {
  collection: Collection
  className?: string
}

/**
 * One card in the /collections grid.
 *
 * Layout, top-to-bottom:
 *
 *   - cover band (gradient, h-32) with corner badges for the
 *     function / industry facets when set
 *   - title (h4) + 2-line description
 *   - curator footer: initial-avatar + "Curated by Name", with a
 *     dataset-count chip on the right
 */
export function CollectionCard({ collection, className }: CollectionCardProps) {
  const cover = collection.coverGradient ?? gradientForId(collection.id)
  const fn = collection.facets?.function
  const industry = collection.facets?.industry

  return (
    <Link
      href={`/collections/${collection.slug}`}
      className={cn(
        "group block h-full transition-transform duration-150",
        "hover:-translate-y-0.5 motion-reduce:hover:translate-y-0",
        className
      )}
    >
      <article
        className={cn(
          "bg-elevated border-subtle relative flex h-full flex-col overflow-hidden rounded-xl border transition-colors",
          "group-hover:border-strong group-hover:shadow-[0_0_0_1px_var(--accent)]"
        )}
      >
        {/* Cover band — gradient determined by slug. Corner badges
            surface the facets without needing to peek at the body. */}
        <div
          className="relative h-32 w-full"
          style={{ background: cover }}
          aria-hidden="true"
        >
          {fn ? (
            <Badge
              variant="neutral"
              className="absolute left-3 top-3 capitalize backdrop-blur-sm"
            >
              {fn.replace(/-/g, " ")}
            </Badge>
          ) : null}
          {industry ? (
            <Badge
              variant="neutral"
              className="absolute right-3 top-3 capitalize backdrop-blur-sm"
            >
              {industry}
            </Badge>
          ) : null}
        </div>

        <div className="flex flex-1 flex-col p-6">
          <h3 className="text-h4 font-semibold tracking-tight">
            {collection.title}
          </h3>
          <p className="text-secondary text-body mt-2 line-clamp-2">
            {collection.description}
          </p>

          {/* Curator row — pinned to the bottom so cards line up no
              matter how long the description wraps. */}
          <div className="mt-auto flex items-center gap-3 pt-4">
            <CuratorAvatar name={collection.curator.name} id={collection.id} />
            <span className="text-tertiary text-caption truncate">
              Curated by{" "}
              <span className="text-secondary font-medium">
                {collection.curator.name}
              </span>
            </span>
            <span className="ml-auto">
              <Badge variant="neutral" className="font-mono text-micro">
                {collection.datasetSlugs.length} datasets
              </Badge>
            </span>
          </div>
        </div>
      </article>
    </Link>
  )
}

/**
 * Tiny circular avatar showing the curator's initials.
 *
 * We don't ship real avatars in the mock fixtures and the design
 * brief explicitly calls for "a small circular bg with initials in
 * accent color." The deterministic gradient ties the avatar to the
 * collection so two cards by the same curator don't look identical.
 */
function CuratorAvatar({ name, id }: { name: string; id: string }) {
  const initials = name
    .split(/\s+/)
    .map((part) => part[0] ?? "")
    .filter(Boolean)
    .slice(0, 2)
    .join("")
    .toUpperCase()
  return (
    <span
      aria-hidden="true"
      className="border-subtle flex size-7 shrink-0 items-center justify-center rounded-full border text-[10px] font-semibold uppercase"
      style={{
        background: gradientForId(`${id}-avatar`),
        color: "rgba(255,255,255,0.92)",
      }}
    >
      {initials || "·"}
    </span>
  )
}
