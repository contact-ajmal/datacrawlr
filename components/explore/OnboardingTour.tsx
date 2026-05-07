"use client"

import { useEffect, useState } from "react"
import { AnimatePresence, motion } from "framer-motion"

import { WhisperCard } from "@/components/shared/Cards"
import { Button } from "@/components/ui/button"

const STORAGE_KEY = "datacrawlr:explore-onboarded"

const STEPS = [
  {
    title: "Drag to pan, scroll to zoom",
    body: "Hold the canvas and drag to move around. Scroll your trackpad or wheel to zoom in and out.",
  },
  {
    title: "Click a node to see its connections",
    body: "Selecting a dataset highlights its 1-hop neighbors and dims everything else, so you can read the local cluster at a glance.",
  },
  {
    title: "Search above to jump to a dataset",
    body: "Use the search input at the top to filter and highlight specific datasets. Press ↵ to focus on the top match.",
  },
]

export function OnboardingTour() {
  const [open, setOpen] = useState(false)
  const [step, setStep] = useState(0)

  useEffect(() => {
    if (typeof window === "undefined") return
    try {
      const seen = window.localStorage.getItem(STORAGE_KEY)
      if (!seen) setOpen(true)
    } catch {
      // localStorage disabled — skip onboarding silently
    }
  }, [])

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") dismiss()
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [open])

  const dismiss = () => {
    try {
      window.localStorage.setItem(STORAGE_KEY, "1")
    } catch {
      // ignore
    }
    setOpen(false)
  }

  const next = () => {
    if (step < STEPS.length - 1) setStep((s) => s + 1)
    else dismiss()
  }

  return (
    <AnimatePresence>
      {open ? (
        <motion.div
          key="tour"
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: 8 }}
          transition={{ duration: 0.2, ease: "easeOut" }}
          className="absolute bottom-4 left-1/2 z-30 -translate-x-1/2"
        >
          <WhisperCard className="w-[min(22rem,calc(100vw-2rem))] p-4 shadow-[0_0_60px_rgba(94,234,212,0.08)]">
            <div className="text-tertiary text-micro font-mono uppercase tracking-wider">
              Tour · {step + 1} / {STEPS.length}
            </div>
            <div className="text-primary text-body mt-1 font-semibold">
              {STEPS[step].title}
            </div>
            <p className="text-secondary text-caption mt-1.5">
              {STEPS[step].body}
            </p>
            <div className="mt-4 flex items-center justify-between">
              <button
                type="button"
                onClick={dismiss}
                className="text-tertiary hover:text-secondary text-caption transition-colors"
              >
                Skip
              </button>
              <Button size="sm" onClick={next}>
                {step < STEPS.length - 1 ? "Next" : "Got it"}
              </Button>
            </div>
          </WhisperCard>
        </motion.div>
      ) : null}
    </AnimatePresence>
  )
}
