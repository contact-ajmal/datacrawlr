"use client"

import { useState } from "react"

import { CommandPalette } from "@/components/search/CommandPalette"
import { ShortcutsModal } from "@/components/search/ShortcutsModal"
import { useKeyboardShortcut } from "@/hooks/use-keyboard-shortcut"
import { useCommandPalette } from "@/lib/stores/command-palette"

export function GlobalShortcuts() {
  const togglePalette = useCommandPalette((s) => s.toggle)
  const [shortcutsOpen, setShortcutsOpen] = useState(false)

  useKeyboardShortcut("mod+k", togglePalette, { preventDefault: true })
  useKeyboardShortcut("?", () => setShortcutsOpen(true))

  return (
    <>
      <CommandPalette />
      <ShortcutsModal open={shortcutsOpen} onOpenChange={setShortcutsOpen} />
    </>
  )
}
