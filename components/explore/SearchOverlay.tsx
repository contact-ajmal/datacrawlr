"use client"

import { type FormEvent, useEffect, useState } from "react"
import { Search, X } from "lucide-react"

import type { GraphNode } from "@/lib/types"

interface SearchOverlayProps {
  nodes: GraphNode[]
  onMatchChange: (matchedSlugs: string[]) => void
  onFocus: (slug: string) => void
}

export function SearchOverlay({
  nodes,
  onMatchChange,
  onFocus,
}: SearchOverlayProps) {
  const [value, setValue] = useState("")

  useEffect(() => {
    const q = value.trim().toLowerCase()
    if (!q) {
      onMatchChange([])
      return
    }
    const matches = nodes
      .filter(
        (n) =>
          n.label.toLowerCase().includes(q) ||
          n.slug.toLowerCase().includes(q) ||
          n.modality.includes(q)
      )
      .map((n) => n.slug)
    onMatchChange(matches)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value, nodes])

  const onSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const q = value.trim().toLowerCase()
    if (!q) return
    const top = nodes.find(
      (n) =>
        n.label.toLowerCase().includes(q) || n.slug.toLowerCase().includes(q)
    )
    if (top) onFocus(top.slug)
  }

  return (
    <form
      onSubmit={onSubmit}
      className="bg-overlay/90 border-subtle absolute left-1/2 top-4 z-20 flex h-11 w-[min(24rem,calc(100%-2rem))] -translate-x-1/2 items-center gap-2 rounded-lg border px-3 backdrop-blur-md focus-within:border-accent focus-within:ring-2 focus-within:ring-accent-glow transition-colors"
    >
      <Search
        className="text-tertiary size-4 shrink-0"
        aria-hidden="true"
      />
      <input
        type="text"
        value={value}
        onChange={(e) => setValue(e.target.value)}
        placeholder="Search nodes…"
        aria-label="Search graph nodes"
        className="text-primary text-body placeholder:text-tertiary flex-1 bg-transparent outline-none"
      />
      {value ? (
        <button
          type="button"
          onClick={() => setValue("")}
          aria-label="Clear search"
          className="text-tertiary hover:text-primary"
        >
          <X className="size-4" />
        </button>
      ) : null}
    </form>
  )
}
