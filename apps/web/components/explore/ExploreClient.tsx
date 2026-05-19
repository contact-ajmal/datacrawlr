"use client"

import { useEffect, useMemo, useRef, useState } from "react"
import { useSearchParams } from "next/navigation"
import { ChevronLeft, ChevronRight } from "lucide-react"

import {
  type ClusterMode,
  type ConstellationCanvasHandle,
  ConstellationCanvas,
} from "@/components/explore/ConstellationCanvas"
import { Controls } from "@/components/explore/Controls"
import { FiltersPanel } from "@/components/explore/FiltersPanel"
import { MobileFallback } from "@/components/explore/MobileFallback"
import { NodeDetailPanel } from "@/components/explore/NodeDetailPanel"
import { OnboardingTour } from "@/components/explore/OnboardingTour"
import { SearchOverlay } from "@/components/explore/SearchOverlay"
import { Button } from "@/components/ui/button"
import { useMediaQuery } from "@/hooks/use-media-query"
import { getDatasets, getGraph } from "@/lib/data"
import type { Dataset, GraphEdge, GraphNode, Modality } from "@/lib/types"
import { cn } from "@/lib/utils"

const ALL_MODALITIES: Modality[] = [
  "text",
  "image",
  "audio",
  "video",
  "tabular",
  "multimodal",
  "graph",
  "time_series",
  "other",
]
const ALL_EDGE_KINDS: GraphEdge["kind"][] = [
  "derived",
  "similar",
  "benchmark",
  "cites",
]

export function ExploreClient() {
  const isDesktop = useMediaQuery("(min-width: 768px)")
  const searchParams = useSearchParams()
  const focusSlug = searchParams.get("focus") ?? undefined

  const canvasRef = useRef<ConstellationCanvasHandle | null>(null)

  const [enabledModalities, setEnabledModalities] = useState<Set<Modality>>(
    () => new Set(ALL_MODALITIES)
  )
  const [enabledEdgeKinds, setEnabledEdgeKinds] = useState<
    Set<GraphEdge["kind"]>
  >(() => new Set(ALL_EDGE_KINDS))
  const [clusterMode, setClusterMode] = useState<ClusterMode>("none")
  const [selectedSlug, setSelectedSlug] = useState<string | null>(null)
  const [highlightedSlugs, setHighlightedSlugs] = useState<string[]>([])
  const [railCollapsed, setRailCollapsed] = useState(false)

  const [fullGraph, setFullGraph] = useState<{
    nodes: GraphNode[]
    edges: GraphEdge[]
  }>({ nodes: [], edges: [] })
  const [datasets, setDatasets] = useState<Dataset[]>([])

  useEffect(() => {
    let active = true
    Promise.all([getGraph(), getDatasets(500)])
      .then(([g, ds]) => {
        if (!active) return
        setFullGraph(g)
        setDatasets(ds)
      })
      .catch(() => {
        if (!active) return
        setFullGraph({ nodes: [], edges: [] })
        setDatasets([])
      })
    return () => {
      active = false
    }
  }, [])


  const filteredNodes = useMemo(
    () => fullGraph.nodes.filter((n) => enabledModalities.has(n.modality)),
    [fullGraph.nodes, enabledModalities]
  )
  const visibleIdSet = useMemo(
    () => new Set(filteredNodes.map((n) => n.id)),
    [filteredNodes]
  )
  const filteredEdges = useMemo(
    () =>
      fullGraph.edges.filter(
        (e) =>
          enabledEdgeKinds.has(e.kind) &&
          visibleIdSet.has(typeof e.source === "string" ? e.source : "") &&
          visibleIdSet.has(typeof e.target === "string" ? e.target : "")
      ),
    [fullGraph.edges, enabledEdgeKinds, visibleIdSet]
  )

  const modalityCounts = useMemo(() => {
    const out = {} as Record<Modality, number>
    for (const m of ALL_MODALITIES) out[m] = 0
    for (const n of fullGraph.nodes) out[n.modality]++
    return out
  }, [fullGraph.nodes])

  const edgeKindCounts = useMemo(() => {
    const out = {} as Record<GraphEdge["kind"], number>
    for (const k of ALL_EDGE_KINDS) out[k] = 0
    for (const e of filteredEdges) out[e.kind]++
    return out
  }, [filteredEdges])

  const nodeMeta = useMemo(() => {
    const m = new Map<
      string,
      { description?: string; tagKey?: string; sourceKey?: string }
    >()
    for (const d of datasets) {
      m.set(d.id, {
        description: d.description,
        tagKey: d.tags[0] ?? "_",
        sourceKey: d.sources[0]?.provider ?? "_",
      })
    }
    return m
  }, [datasets])

  const connections = useMemo(() => {
    if (!selectedSlug) return []
    const selected = datasets.find((d) => d.slug === selectedSlug)
    if (!selected) return []
    const out: {
      slug: string
      name: string
      kind: GraphEdge["kind"]
      weight: number
    }[] = []
    for (const e of fullGraph.edges) {
      if (!enabledEdgeKinds.has(e.kind)) continue
      const otherId =
        e.source === selected.id
          ? e.target
          : e.target === selected.id
            ? e.source
            : null
      if (!otherId) continue
      const other = datasets.find((d) => d.id === otherId)
      if (!other || !visibleIdSet.has(other.id)) continue
      out.push({
        slug: other.slug,
        name: other.name,
        kind: e.kind,
        weight: e.weight,
      })
    }
    return out.sort((a, b) => b.weight - a.weight)
  }, [selectedSlug, enabledEdgeKinds, visibleIdSet, datasets, fullGraph.edges])

  const toggleModality = (m: Modality) => {
    setEnabledModalities((curr) => {
      const next = new Set(curr)
      if (next.has(m)) next.delete(m)
      else next.add(m)
      return next
    })
  }
  const toggleEdgeKind = (k: GraphEdge["kind"]) => {
    setEnabledEdgeKinds((curr) => {
      const next = new Set(curr)
      if (next.has(k)) next.delete(k)
      else next.add(k)
      return next
    })
  }

  const handleSearchFocus = (slug: string) => {
    canvasRef.current?.focusOnNode(slug)
  }

  if (!isDesktop) {
    return <MobileFallback />
  }

  return (
    <div className="flex h-[calc(100vh-56px)] overflow-hidden">
      <aside
        className={cn(
          "border-subtle bg-base relative shrink-0 overflow-y-auto border-r transition-[width] duration-200",
          railCollapsed ? "w-12" : "w-80"
        )}
      >
        {railCollapsed ? null : (
          <div className="p-6">
            {selectedSlug ? (
              <NodeDetailPanel
                slug={selectedSlug}
                connections={connections}
                onBack={() => setSelectedSlug(null)}
              />
            ) : (
              <FiltersPanel
                enabledModalities={enabledModalities}
                enabledEdgeKinds={enabledEdgeKinds}
                modalityCounts={modalityCounts}
                edgeKindCounts={edgeKindCounts}
                visibleNodeCount={filteredNodes.length}
                visibleEdgeCount={filteredEdges.length}
                clusterMode={clusterMode}
                onToggleModality={toggleModality}
                onToggleEdgeKind={toggleEdgeKind}
                onClusterModeChange={setClusterMode}
              />
            )}
          </div>
        )}
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label={railCollapsed ? "Expand panel" : "Collapse panel"}
          onClick={() => setRailCollapsed((v) => !v)}
          className="absolute right-1 top-2"
        >
          {railCollapsed ? (
            <ChevronRight className="size-4" />
          ) : (
            <ChevronLeft className="size-4" />
          )}
        </Button>
      </aside>

      <main id="main" className="bg-hero-gradient relative flex-1">
        <SearchOverlay
          nodes={filteredNodes}
          onMatchChange={setHighlightedSlugs}
          onFocus={handleSearchFocus}
        />
        <ConstellationCanvas
          ref={canvasRef}
          nodes={filteredNodes}
          edges={filteredEdges}
          focusSlug={focusSlug}
          highlightedSlugs={new Set(highlightedSlugs)}
          selectedSlug={selectedSlug}
          clusterMode={clusterMode}
          nodeMeta={nodeMeta}
          onSelect={setSelectedSlug}
        />
        <Controls
          onZoomIn={() => canvasRef.current?.zoomBy(1.25)}
          onZoomOut={() => canvasRef.current?.zoomBy(0.8)}
          onReset={() => canvasRef.current?.resetView()}
        />
        <OnboardingTour />
      </main>
    </div>
  )
}
