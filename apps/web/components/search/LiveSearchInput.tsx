"use client"

import {
  forwardRef,
  useCallback,
  useEffect,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
} from "react"
import { useRouter } from "next/navigation"
import { AnimatePresence, motion } from "framer-motion"
import { Search } from "lucide-react"

import { Badge } from "@/components/ui/badge"
import { Shimmer } from "@/components/shared/Shimmer"
import { useDebounce } from "@/hooks/use-debounce"
import { useOnClickOutside } from "@/hooks/use-on-click-outside"
import { suggestDatasets } from "@/lib/data"
import { MODALITY_ICONS } from "@/lib/modality-icons"
import { fadeIn } from "@/lib/motion-variants"
import type { DatasetSuggestion, Modality } from "@/lib/types"
import { cn } from "@/lib/utils"

export interface LiveSearchInputHandle {
  /** Programmatically set the input's value (and re-trigger suggestions). */
  setQuery: (q: string) => void
  /** Move focus to the underlying <input>. */
  focus: () => void
}

interface LiveSearchInputProps {
  placeholder?: string
  size?: "lg" | "md"
  autoFocus?: boolean
  /** Called when the user submits (enter on empty selection, or clicks search). */
  onSubmit?: (q: string) => void
  className?: string
}

const MIN_LEN = 2
const DEBOUNCE_MS = 180

export const LiveSearchInput = forwardRef<
  LiveSearchInputHandle,
  LiveSearchInputProps
>(function LiveSearchInput(
  {
    placeholder = "Find datasets for anything…",
    size = "md",
    autoFocus,
    onSubmit,
    className,
  },
  ref
) {
  const router = useRouter()
  const inputRef = useRef<HTMLInputElement | null>(null)
  const containerRef = useRef<HTMLDivElement | null>(null)

  const [query, setQuery] = useState("")
  const [focused, setFocused] = useState(false)
  const [suggestions, setSuggestions] = useState<DatasetSuggestion[]>([])
  const [isLoading, setIsLoading] = useState(false)
  const [activeIndex, setActiveIndex] = useState(-1)

  const debouncedQuery = useDebounce(query, DEBOUNCE_MS)

  // Race-safe fetch: each effect run gets an AbortController; only the
  // most recent one is allowed to write back into state.
  useEffect(() => {
    if (debouncedQuery.trim().length < MIN_LEN) {
      setSuggestions([])
      setIsLoading(false)
      return
    }
    const controller = new AbortController()
    let active = true
    setIsLoading(true)
    suggestDatasets(debouncedQuery, 6)
      .then((rows) => {
        if (!active || controller.signal.aborted) return
        setSuggestions(rows)
        setActiveIndex(-1)
        setIsLoading(false)
      })
      .catch(() => {
        if (!active || controller.signal.aborted) return
        setSuggestions([])
        setIsLoading(false)
      })
    return () => {
      active = false
      controller.abort()
    }
  }, [debouncedQuery])

  useImperativeHandle(ref, () => ({
    setQuery: (q) => {
      setQuery(q)
      inputRef.current?.focus()
    },
    focus: () => inputRef.current?.focus(),
  }))

  useOnClickOutside(containerRef, () => {
    setFocused(false)
    setActiveIndex(-1)
  })

  const trimmed = query.trim()
  const hasQuery = trimmed.length >= MIN_LEN
  const showDropdown =
    focused && hasQuery && (isLoading || suggestions.length > 0 || debouncedQuery.trim().length >= MIN_LEN)

  const submit = useCallback(
    (q: string) => {
      const final = q.trim()
      if (!final) return
      onSubmit?.(final)
      router.push(`/search?q=${encodeURIComponent(final)}`)
    },
    [onSubmit, router]
  )

  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (!showDropdown && e.key !== "Enter") return
    if (e.key === "ArrowDown") {
      e.preventDefault()
      setActiveIndex((i) =>
        suggestions.length === 0 ? -1 : (i + 1) % suggestions.length
      )
    } else if (e.key === "ArrowUp") {
      e.preventDefault()
      setActiveIndex((i) =>
        suggestions.length === 0
          ? -1
          : (i - 1 + suggestions.length) % suggestions.length
      )
    } else if (e.key === "Enter") {
      e.preventDefault()
      if (activeIndex >= 0 && suggestions[activeIndex]) {
        router.push(`/datasets/${suggestions[activeIndex].slug}`)
        setFocused(false)
      } else {
        submit(query)
      }
    } else if (e.key === "Escape") {
      e.preventDefault()
      setQuery("")
      setFocused(false)
      setActiveIndex(-1)
      inputRef.current?.blur()
    }
  }

  const dims = useMemo(
    () =>
      size === "lg"
        ? {
            wrapper: "h-16 rounded-xl px-2",
            input: "text-lead",
            icon: "size-5",
            iconWrap: "ml-3",
          }
        : {
            wrapper: "h-11 rounded-md px-2",
            input: "text-body",
            icon: "size-4",
            iconWrap: "ml-2",
          },
    [size]
  )

  return (
    <div ref={containerRef} className={cn("relative w-full", className)}>
      <div
        className={cn(
          "bg-elevated border-subtle focus-within:border-accent focus-within:ring-accent-glow flex items-center gap-2 border transition-all duration-150 focus-within:ring-2",
          dims.wrapper
        )}
      >
        <Search
          className={cn("text-tertiary shrink-0", dims.icon, dims.iconWrap)}
          aria-hidden="true"
        />
        <input
          ref={inputRef}
          type="text"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onFocus={() => setFocused(true)}
          onKeyDown={onKeyDown}
          placeholder={placeholder}
          aria-label="Search datasets"
          aria-autocomplete="list"
          aria-controls={showDropdown ? "live-search-listbox" : undefined}
          aria-expanded={showDropdown}
          role="combobox"
          autoFocus={autoFocus}
          data-primary-search="true"
          className={cn(
            "text-primary placeholder:text-tertiary flex-1 border-0 bg-transparent outline-none focus:ring-0",
            dims.input
          )}
        />
      </div>

      <AnimatePresence>
        {showDropdown ? (
          <motion.div
            variants={fadeIn}
            initial="hidden"
            animate="visible"
            exit="hidden"
            id="live-search-listbox"
            role="listbox"
            className="bg-overlay border-strong absolute left-0 right-0 mt-2 max-h-[480px] overflow-y-auto rounded-xl border p-2 shadow-[0_20px_60px_rgba(0,0,0,0.4)] backdrop-blur-md"
          >
            {isLoading && suggestions.length === 0 ? (
              <SkeletonRows />
            ) : suggestions.length === 0 ? (
              <NoMatchesRow query={trimmed} onSubmit={() => submit(query)} />
            ) : (
              <ul className="flex flex-col">
                {suggestions.map((s, i) => (
                  <SuggestionRow
                    key={s.slug}
                    suggestion={s}
                    active={i === activeIndex}
                    onMouseEnter={() => setActiveIndex(i)}
                    onClick={() => {
                      router.push(`/datasets/${s.slug}`)
                      setFocused(false)
                    }}
                  />
                ))}
              </ul>
            )}
            <Footer query={trimmed} onSubmit={() => submit(query)} />
          </motion.div>
        ) : null}
      </AnimatePresence>
    </div>
  )
})

function SuggestionRow({
  suggestion,
  active,
  onClick,
  onMouseEnter,
}: {
  suggestion: DatasetSuggestion
  active: boolean
  onClick: () => void
  onMouseEnter: () => void
}) {
  const Icon = MODALITY_ICONS[suggestion.modality as Modality] ?? MODALITY_ICONS.other
  return (
    <li
      role="option"
      aria-selected={active}
      onClick={onClick}
      onMouseEnter={onMouseEnter}
      className={cn(
        "flex cursor-pointer items-center gap-3 rounded-md px-3 py-2.5 transition-colors",
        active ? "bg-elevated" : "hover:bg-elevated"
      )}
    >
      <Icon className="text-accent size-4 shrink-0" aria-hidden="true" />
      <div className="min-w-0 flex-1">
        <div className="text-primary text-body truncate font-medium">
          {suggestion.name}
        </div>
        <div className="text-tertiary text-micro line-clamp-1">
          {suggestion.description}
        </div>
      </div>
      <Badge variant="neutral" className="shrink-0 capitalize">
        {String(suggestion.sourcePlatform).replace(/_/g, " ")}
      </Badge>
    </li>
  )
}

function SkeletonRows() {
  return (
    <ul className="flex flex-col">
      {Array.from({ length: 3 }).map((_, i) => (
        <li key={i} className="flex items-center gap-3 rounded-md px-3 py-2.5">
          <Shimmer className="size-4 rounded" />
          <div className="min-w-0 flex-1 space-y-1.5">
            <Shimmer className="h-4 w-2/3 rounded" />
            <Shimmer className="h-3 w-4/5 rounded" />
          </div>
          <Shimmer className="h-5 w-16 rounded-full" />
        </li>
      ))}
    </ul>
  )
}

function NoMatchesRow({
  query,
  onSubmit,
}: {
  query: string
  onSubmit: () => void
}) {
  return (
    <button
      type="button"
      onClick={onSubmit}
      className="hover:bg-elevated text-secondary text-caption flex w-full items-center justify-between rounded-md px-3 py-2.5 transition-colors"
    >
      <span>
        No matches for{" "}
        <span className="text-primary font-medium">&ldquo;{query}&rdquo;</span>
      </span>
      <span className="text-tertiary text-micro font-mono uppercase tracking-wider">
        Press ↵ to search anyway
      </span>
    </button>
  )
}

function Footer({
  query,
  onSubmit,
}: {
  query: string
  onSubmit: () => void
}) {
  return (
    <button
      type="button"
      onClick={onSubmit}
      className="border-subtle text-text-secondary hover:text-primary text-caption mt-2 flex w-full items-center justify-between border-t px-3 py-1.5 pt-2 text-left transition-colors"
    >
      <span>
        Press ↵ to search for{" "}
        <span className="text-primary font-medium">&ldquo;{query}&rdquo;</span>
      </span>
    </button>
  )
}
