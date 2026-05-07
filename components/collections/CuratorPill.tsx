import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar"
import type { Curator } from "@/lib/types"
import { cn } from "@/lib/utils"

interface CuratorPillProps {
  curator: Curator
  meta?: string
  size?: "sm" | "md"
  className?: string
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

export function CuratorPill({
  curator,
  meta,
  size = "md",
  className,
}: CuratorPillProps) {
  const avatarSize = size === "sm" ? "size-6" : "size-7"
  return (
    <div
      className={cn(
        "bg-elevated border-subtle inline-flex items-center gap-2 rounded-full border px-3 py-1.5",
        className
      )}
    >
      <Avatar className={cn(avatarSize, "shrink-0")}>
        {curator.avatar ? <AvatarImage src={curator.avatar} alt={curator.name} /> : null}
        <AvatarFallback className="text-accent bg-base text-micro font-mono">
          {initials(curator.name)}
        </AvatarFallback>
      </Avatar>
      <span className="text-primary text-caption font-medium">
        {curator.name}
      </span>
      {meta ? (
        <>
          <span className="text-tertiary opacity-50" aria-hidden="true">
            ·
          </span>
          <span className="text-tertiary text-caption font-mono">{meta}</span>
        </>
      ) : null}
    </div>
  )
}
