import Link from "next/link"

import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar"
import { Badge } from "@/components/ui/badge"
import { StandardCard, WhisperCard } from "@/components/shared/Cards"
import { gradientForId } from "@/lib/collection-gradients"
import type { Collection, Curator } from "@/lib/types"

interface CuratorRailProps {
  curator: Curator
  related: Collection[]
}

function initials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .map((p) => p[0])
    .slice(0, 2)
    .join("")
    .toUpperCase()
}

export function CuratorRail({ curator, related }: CuratorRailProps) {
  return (
    <aside className="space-y-4 lg:sticky lg:top-32 lg:self-start">
      <StandardCard className="hover:translate-y-0 hover:border-subtle hover:bg-elevated p-5">
        <div className="text-secondary text-caption mb-4 font-semibold uppercase tracking-wider">
          About the curator
        </div>
        <div className="flex items-center gap-3">
          <Avatar className="size-12 shrink-0">
            {curator.avatar ? (
              <AvatarImage src={curator.avatar} alt={curator.name} />
            ) : null}
            <AvatarFallback className="text-accent bg-base text-caption font-mono">
              {initials(curator.name)}
            </AvatarFallback>
          </Avatar>
          <div className="min-w-0 flex-1">
            <div className="text-primary text-body font-semibold">
              {curator.name}
            </div>
          </div>
        </div>
        <p className="text-secondary text-caption mt-3 leading-relaxed">
          {curator.bio}
        </p>
      </StandardCard>

      {related.length > 0 ? (
        <WhisperCard className="p-5">
          <div className="text-secondary text-caption mb-3 font-semibold uppercase tracking-wider">
            More from this curator
          </div>
          <ul className="flex flex-col">
            {related.map((c) => (
              <li
                key={c.id}
                className="border-subtle border-b last:border-0"
              >
                <Link
                  href={`/collections/${c.slug}`}
                  className="hover:bg-overlay -mx-2 flex items-center gap-3 rounded-md px-2 py-3 transition-colors"
                >
                  <span
                    aria-hidden="true"
                    className="size-8 shrink-0 rounded-md"
                    style={{ background: gradientForId(c.id) }}
                  />
                  <div className="min-w-0 flex-1">
                    <div className="text-primary text-caption truncate font-medium">
                      {c.title}
                    </div>
                    <div className="text-tertiary text-micro mt-0.5 font-mono">
                      {c.datasetSlugs.length} datasets ·{" "}
                      <Badge variant="neutral" className="ml-1">
                        {c.tag}
                      </Badge>
                    </div>
                  </div>
                </Link>
              </li>
            ))}
          </ul>
        </WhisperCard>
      ) : null}
    </aside>
  )
}
