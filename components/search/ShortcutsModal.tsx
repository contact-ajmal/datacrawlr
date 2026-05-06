"use client"

import { Dialog as DialogPrimitive } from "radix-ui"

import { Kbd } from "@/components/shared/Kbd"

const SHORTCUTS: { keys: string[]; description: string }[] = [
  { keys: ["⌘", "K"], description: "Open command palette" },
  { keys: ["/"], description: "Focus inline search" },
  { keys: ["Esc"], description: "Close palette or modal" },
  { keys: ["g", "h"], description: "Go to home" },
  { keys: ["g", "s"], description: "Go to search" },
  { keys: ["g", "e"], description: "Go to explore" },
  { keys: ["?"], description: "Show this shortcuts list" },
]

interface ShortcutsModalProps {
  open: boolean
  onOpenChange: (open: boolean) => void
}

export function ShortcutsModal({ open, onOpenChange }: ShortcutsModalProps) {
  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:animate-in data-[state=open]:fade-in-0" />
        <DialogPrimitive.Content
          aria-describedby={undefined}
          className="bg-overlay border-strong fixed left-1/2 top-1/2 z-50 w-[calc(100%-2rem)] max-w-md -translate-x-1/2 -translate-y-1/2 overflow-hidden rounded-xl border p-6 shadow-[0_0_60px_rgba(94,234,212,0.08)] outline-none data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=closed]:zoom-out-95 data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=open]:zoom-in-95"
        >
          <DialogPrimitive.Title className="text-h4 mb-1 font-semibold">
            Keyboard shortcuts
          </DialogPrimitive.Title>
          <DialogPrimitive.Description className="text-tertiary text-caption mb-5">
            Quick reference for navigating Datacrawlr.
          </DialogPrimitive.Description>
          <ul className="border-subtle divide-subtle divide-y border-y">
            {SHORTCUTS.map((s) => (
              <li
                key={s.description}
                className="flex items-center justify-between gap-4 py-2.5"
              >
                <span className="text-secondary text-caption">
                  {s.description}
                </span>
                <span className="inline-flex items-center gap-1">
                  {s.keys.map((k) => (
                    <Kbd key={k}>{k}</Kbd>
                  ))}
                </span>
              </li>
            ))}
          </ul>
          <p className="text-tertiary text-micro mt-4">
            More shortcuts will be wired in Phase 8.
          </p>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  )
}
