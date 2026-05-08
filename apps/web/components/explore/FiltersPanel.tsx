"use client"

import { Check } from "lucide-react"

import { type ClusterMode } from "@/components/explore/ConstellationCanvas"
import { WhisperCard } from "@/components/shared/Cards"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { EDGE_COLOR, MODALITY_SWATCH } from "@/lib/modality-colors"
import type { GraphEdge, Modality } from "@/lib/types"

const MODALITIES: { value: Modality; label: string }[] = [
  { value: "text", label: "Text" },
  { value: "image", label: "Image" },
  { value: "audio", label: "Audio" },
  { value: "video", label: "Video" },
  { value: "tabular", label: "Tabular" },
  { value: "multimodal", label: "Multimodal" },
]

const EDGE_KINDS: { value: GraphEdge["kind"]; label: string }[] = [
  { value: "derived", label: "Derived" },
  { value: "similar", label: "Similar" },
  { value: "benchmark", label: "Benchmark" },
  { value: "cites", label: "Cites" },
]

const CLUSTER_OPTIONS: { value: ClusterMode; label: string }[] = [
  { value: "none", label: "None" },
  { value: "modality", label: "Modality" },
  { value: "tag", label: "Tag" },
  { value: "source", label: "Source" },
]

interface FiltersPanelProps {
  enabledModalities: Set<Modality>
  enabledEdgeKinds: Set<GraphEdge["kind"]>
  modalityCounts: Record<Modality, number>
  edgeKindCounts: Record<GraphEdge["kind"], number>
  visibleNodeCount: number
  visibleEdgeCount: number
  clusterMode: ClusterMode
  onToggleModality: (m: Modality) => void
  onToggleEdgeKind: (k: GraphEdge["kind"]) => void
  onClusterModeChange: (mode: ClusterMode) => void
}

export function FiltersPanel(props: FiltersPanelProps) {
  const {
    enabledModalities,
    enabledEdgeKinds,
    modalityCounts,
    edgeKindCounts,
    visibleNodeCount,
    visibleEdgeCount,
    clusterMode,
    onToggleModality,
    onToggleEdgeKind,
    onClusterModeChange,
  } = props

  const currentCluster =
    CLUSTER_OPTIONS.find((c) => c.value === clusterMode) ?? CLUSTER_OPTIONS[0]

  return (
    <div className="space-y-6">
      <h2 className="text-h4 font-semibold">Explore filters</h2>

      <Section title="Modality">
        <ul className="flex flex-col gap-2">
          {MODALITIES.map((m) => (
            <li key={m.value}>
              <label className="text-secondary hover:text-primary text-caption flex cursor-pointer items-center gap-2 transition-colors">
                <Checkbox
                  checked={enabledModalities.has(m.value)}
                  onCheckedChange={() => onToggleModality(m.value)}
                />
                <span
                  aria-hidden="true"
                  className="size-2.5 shrink-0 rounded-full"
                  style={{ background: MODALITY_SWATCH[m.value] }}
                />
                <span className="flex-1">{m.label}</span>
                <span className="text-tertiary text-micro font-mono">
                  {modalityCounts[m.value] ?? 0}
                </span>
              </label>
            </li>
          ))}
        </ul>
      </Section>

      <Section title="Edge types">
        <ul className="flex flex-col gap-2">
          {EDGE_KINDS.map((k) => {
            const enabled = enabledEdgeKinds.has(k.value)
            return (
              <li key={k.value}>
                <button
                  type="button"
                  onClick={() => onToggleEdgeKind(k.value)}
                  className="text-secondary hover:text-primary text-caption -mx-2 flex w-full items-center gap-2 rounded-md px-2 py-1 transition-colors"
                  aria-pressed={enabled}
                >
                  <span
                    aria-hidden="true"
                    className="block h-[2px] w-6 rounded-full"
                    style={{
                      backgroundColor: EDGE_COLOR[k.value].stroke,
                      opacity: enabled ? 1 : 0.3,
                    }}
                  />
                  <span className="flex-1 text-left">{k.label}</span>
                  <span className="text-tertiary text-micro font-mono">
                    {edgeKindCounts[k.value] ?? 0}
                  </span>
                  <span
                    className={`size-3 shrink-0 rounded-sm border ${enabled ? "bg-accent border-accent" : "border-strong bg-transparent"}`}
                  >
                    {enabled ? (
                      <Check
                        className="text-base size-3"
                        strokeWidth={3}
                        aria-hidden="true"
                      />
                    ) : null}
                  </span>
                </button>
              </li>
            )
          })}
        </ul>
      </Section>

      <Section title="Cluster by">
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="secondary" size="sm" className="w-full justify-between">
              {currentCluster.label}
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent
            align="start"
            className="bg-overlay border-subtle min-w-[14rem]"
          >
            {CLUSTER_OPTIONS.map((opt) => (
              <DropdownMenuItem
                key={opt.value}
                onSelect={() => onClusterModeChange(opt.value)}
                className="text-secondary data-[highlighted]:bg-elevated data-[highlighted]:text-primary cursor-pointer text-caption"
              >
                <span className="flex-1">{opt.label}</span>
                {clusterMode === opt.value ? (
                  <Check className="text-accent size-3.5" aria-hidden="true" />
                ) : null}
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
      </Section>

      <WhisperCard className="p-3">
        <div className="text-tertiary text-micro font-mono uppercase tracking-wider">
          Visible
        </div>
        <div className="text-primary text-caption mt-1 font-mono">
          {visibleNodeCount} nodes · {visibleEdgeCount} edges
        </div>
      </WhisperCard>
    </div>
  )
}

function Section({
  title,
  children,
}: {
  title: string
  children: React.ReactNode
}) {
  return (
    <div>
      <div className="text-primary text-caption mb-3 font-semibold uppercase tracking-wider">
        {title}
      </div>
      {children}
    </div>
  )
}
