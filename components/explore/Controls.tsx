"use client"

import { Maximize2, Minus, Plus } from "lucide-react"

import { Button } from "@/components/ui/button"

interface ControlsProps {
  onZoomIn: () => void
  onZoomOut: () => void
  onReset: () => void
}

export function Controls({ onZoomIn, onZoomOut, onReset }: ControlsProps) {
  return (
    <div className="absolute bottom-4 right-4 z-10 flex flex-col gap-2">
      <Button
        variant="secondary"
        size="icon-sm"
        onClick={onZoomIn}
        aria-label="Zoom in"
      >
        <Plus className="size-4" aria-hidden="true" />
      </Button>
      <Button
        variant="secondary"
        size="icon-sm"
        onClick={onZoomOut}
        aria-label="Zoom out"
      >
        <Minus className="size-4" aria-hidden="true" />
      </Button>
      <Button
        variant="secondary"
        size="icon-sm"
        onClick={onReset}
        aria-label="Reset view"
      >
        <Maximize2 className="size-4" aria-hidden="true" />
      </Button>
    </div>
  )
}
