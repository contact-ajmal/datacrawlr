"use client"

import {
  useEffect,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
} from "react"
import { useRouter } from "next/navigation"
import { AnimatePresence, motion } from "framer-motion"
import {
  forceCenter,
  forceCollide,
  forceLink,
  forceManyBody,
  forceSimulation,
  forceX,
  forceY,
  type Simulation,
  type SimulationLinkDatum,
  type SimulationNodeDatum,
} from "d3-force"
import useMeasure from "react-use-measure"

import { Badge } from "@/components/ui/badge"
import { EDGE_COLOR, MODALITY_COLOR } from "@/lib/modality-colors"
import type { GraphEdge, GraphNode, Modality } from "@/lib/types"

type SimNode = SimulationNodeDatum & GraphNode & { description?: string }
type SimEdge = SimulationLinkDatum<SimNode> & {
  kind: GraphEdge["kind"]
  weight: number
}

export type ClusterMode = "none" | "modality" | "tag" | "source"

export interface ConstellationCanvasHandle {
  focusOnNode: (slug: string) => void
  resetView: () => void
  zoomBy: (factor: number) => void
}

interface ConstellationCanvasProps {
  ref?: React.Ref<ConstellationCanvasHandle>
  nodes: GraphNode[]
  edges: GraphEdge[]
  focusSlug?: string
  highlightedSlugs?: Set<string>
  selectedSlug: string | null
  clusterMode?: ClusterMode
  nodeMeta?: Map<string, { description?: string; tagKey?: string; sourceKey?: string }>
  onSelect: (slug: string | null) => void
}

const CHARGE = -200
const LINK_DISTANCE = 80
const COLLIDE_PAD = 4
const IDLE_INTERVAL_MS = 2500
const IDLE_BUMP = 0.08
const MIN_K = 0.4
const MAX_K = 3
const EDGE_VISIBLE_MARGIN = 80

function nodeRadius(n: GraphNode): number {
  // popularity proxy via row-count log; map 1k→3, 1B→18
  const t = Math.min(1, Math.max(0, (Math.log10(Math.max(1, n.size)) - 3) / 6))
  return 4 + t * 14
}

function nodeColor(modality: Modality): string {
  return MODALITY_COLOR[modality]
}

export function ConstellationCanvas({
  ref,
  nodes,
  edges,
  focusSlug,
  highlightedSlugs,
  selectedSlug,
  clusterMode = "none",
  nodeMeta,
  onSelect,
}: ConstellationCanvasProps) {
  const router = useRouter()
  const [containerRef, bounds] = useMeasure()
  const svgRef = useRef<SVGSVGElement | null>(null)
  const simRef = useRef<Simulation<SimNode, SimEdge> | null>(null)
  const nodesRef = useRef<SimNode[]>([])
  const edgesRef = useRef<SimEdge[]>([])
  const idleTimer = useRef<number | null>(null)
  const transformRef = useRef({ x: 0, y: 0, k: 1 })
  const animTimer = useRef<number | null>(null)

  const [, force] = useState(0)
  const tick = () => force((t) => (t + 1) % 1_000_000)
  const [transformState, setTransformState] = useState({ x: 0, y: 0, k: 1 })
  const [hoverId, setHoverId] = useState<string | null>(null)
  const [hoverPos, setHoverPos] = useState<{ x: number; y: number } | null>(null)
  const [isPanning, setIsPanning] = useState(false)
  const panStart = useRef<{ x: number; y: number; tx: number; ty: number } | null>(
    null
  )

  const neighborMap = useMemo(() => {
    const map = new Map<string, Set<string>>()
    for (const e of edges) {
      const s = typeof e.source === "string" ? e.source : (e.source as SimNode).id
      const t = typeof e.target === "string" ? e.target : (e.target as SimNode).id
      if (!map.has(s)) map.set(s, new Set())
      if (!map.has(t)) map.set(t, new Set())
      map.get(s)!.add(t)
      map.get(t)!.add(s)
    }
    return map
  }, [edges])

  const focusedId = useMemo(() => {
    if (!focusSlug) return null
    return nodes.find((n) => n.slug === focusSlug)?.id ?? null
  }, [focusSlug, nodes])

  const selectedId = useMemo(() => {
    if (!selectedSlug) return null
    return nodes.find((n) => n.slug === selectedSlug)?.id ?? null
  }, [selectedSlug, nodes])

  // (Re)build simulation when nodes/edges/cluster/bounds change
  useEffect(() => {
    if (bounds.width === 0 || bounds.height === 0) return

    const simNodes: SimNode[] = nodes.map((n) => {
      const prior = nodesRef.current.find((p) => p.id === n.id)
      const meta = nodeMeta?.get(n.id)
      return {
        ...n,
        description: meta?.description,
        x: prior?.x ?? bounds.width / 2 + (Math.random() - 0.5) * 80,
        y: prior?.y ?? bounds.height / 2 + (Math.random() - 0.5) * 80,
        vx: prior?.vx ?? 0,
        vy: prior?.vy ?? 0,
      }
    })
    const simEdges: SimEdge[] = edges.map((e) => ({
      source: e.source,
      target: e.target,
      kind: e.kind,
      weight: e.weight,
    }))

    nodesRef.current = simNodes
    edgesRef.current = simEdges

    const sim = forceSimulation<SimNode, SimEdge>(simNodes)
      .force(
        "link",
        forceLink<SimNode, SimEdge>(simEdges)
          .id((d) => d.id)
          .distance(LINK_DISTANCE)
          .strength((d) => (d as SimEdge).weight * 0.5)
      )
      .force("charge", forceManyBody().strength(CHARGE))
      .force("center", forceCenter(bounds.width / 2, bounds.height / 2))
      .force(
        "collide",
        forceCollide<SimNode>().radius((d) => nodeRadius(d) + COLLIDE_PAD)
      )

    if (clusterMode !== "none" && nodeMeta) {
      const clusterCenters = computeClusterCenters(
        clusterMode,
        simNodes,
        nodeMeta,
        bounds.width,
        bounds.height
      )
      const getCluster = (n: SimNode): string => {
        const meta = nodeMeta.get(n.id)
        if (clusterMode === "modality") return n.modality
        if (clusterMode === "tag") return meta?.tagKey ?? "_"
        if (clusterMode === "source") return meta?.sourceKey ?? "_"
        return "_"
      }
      sim
        .force(
          "clusterX",
          forceX<SimNode>((d) => clusterCenters.get(getCluster(d))?.[0] ?? bounds.width / 2).strength(0.18)
        )
        .force(
          "clusterY",
          forceY<SimNode>((d) => clusterCenters.get(getCluster(d))?.[1] ?? bounds.height / 2).strength(0.18)
        )
    }

    sim.on("tick", tick)

    sim.alpha(1).restart()
    for (let i = 0; i < 300; i++) sim.tick()
    sim.alpha(0.05).alphaDecay(0.005).restart()

    simRef.current = sim

    if (idleTimer.current) window.clearInterval(idleTimer.current)
    idleTimer.current = window.setInterval(() => {
      const s = simRef.current
      if (!s) return
      // Apply tiny random impulses to a few nodes
      const ns = nodesRef.current
      for (let i = 0; i < Math.min(6, ns.length); i++) {
        const r = ns[Math.floor(Math.random() * ns.length)]
        r.vx = (r.vx ?? 0) + (Math.random() - 0.5) * 1.2
        r.vy = (r.vy ?? 0) + (Math.random() - 0.5) * 1.2
      }
      s.alpha(IDLE_BUMP).restart()
    }, IDLE_INTERVAL_MS)

    return () => {
      sim.on("tick", null)
      sim.stop()
      if (idleTimer.current) {
        window.clearInterval(idleTimer.current)
        idleTimer.current = null
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [nodes, edges, bounds.width, bounds.height, clusterMode])

  // Initial focus pan
  useEffect(() => {
    if (!focusedId) return
    if (bounds.width === 0) return
    const id = window.setTimeout(() => focusOnId(focusedId), 350)
    return () => window.clearTimeout(id)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusedId, bounds.width, bounds.height])

  const setTransform = (next: { x: number; y: number; k: number }) => {
    transformRef.current = next
    setTransformState(next)
  }

  const animateTransform = (target: { x: number; y: number; k: number }) => {
    if (animTimer.current) {
      window.cancelAnimationFrame(animTimer.current)
      animTimer.current = null
    }
    const start = transformRef.current
    const startTs = performance.now()
    const duration = 380
    const step = (now: number) => {
      const t = Math.min(1, (now - startTs) / duration)
      const ease = 1 - Math.pow(1 - t, 3)
      setTransform({
        x: start.x + (target.x - start.x) * ease,
        y: start.y + (target.y - start.y) * ease,
        k: start.k + (target.k - start.k) * ease,
      })
      if (t < 1) {
        animTimer.current = window.requestAnimationFrame(step)
      } else {
        animTimer.current = null
      }
    }
    animTimer.current = window.requestAnimationFrame(step)
  }

  const focusOnId = (id: string) => {
    if (bounds.width === 0) return
    const n = nodesRef.current.find((x) => x.id === id)
    if (!n || n.x == null || n.y == null) return
    const k = 1.5
    animateTransform({
      x: bounds.width / 2 - n.x * k,
      y: bounds.height / 2 - n.y * k,
      k,
    })
  }

  useImperativeHandle(
    ref,
    () => ({
      focusOnNode: (slug: string) => {
        const n = nodesRef.current.find((x) => x.slug === slug)
        if (n) focusOnId(n.id)
      },
      resetView: () => animateTransform({ x: 0, y: 0, k: 1 }),
      zoomBy: (factor: number) => {
        const t = transformRef.current
        const cx = bounds.width / 2
        const cy = bounds.height / 2
        const newK = Math.max(MIN_K, Math.min(MAX_K, t.k * factor))
        animateTransform({
          x: cx - (cx - t.x) * (newK / t.k),
          y: cy - (cy - t.y) * (newK / t.k),
          k: newK,
        })
      },
    }),
    // animateTransform / focusOnId are stable refs in practice (defined inside component each render
    // but only read transformRef + bounds), so we intentionally key only on bounds.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [bounds.width, bounds.height]
  )

  const onWheel = (e: React.WheelEvent<SVGSVGElement>) => {
    e.preventDefault()
    const rect = (e.currentTarget as SVGSVGElement).getBoundingClientRect()
    const mx = e.clientX - rect.left
    const my = e.clientY - rect.top
    const t = transformRef.current
    const factor = Math.exp(-e.deltaY * 0.0018)
    const newK = Math.max(MIN_K, Math.min(MAX_K, t.k * factor))
    setTransform({
      x: mx - (mx - t.x) * (newK / t.k),
      y: my - (my - t.y) * (newK / t.k),
      k: newK,
    })
  }

  const onMouseDownEmpty = (e: React.MouseEvent<SVGSVGElement>) => {
    if ((e.target as Element).tagName === "circle") return
    setIsPanning(true)
    panStart.current = {
      x: e.clientX,
      y: e.clientY,
      tx: transformRef.current.x,
      ty: transformRef.current.y,
    }
    onSelect(null)
  }

  useEffect(() => {
    if (!isPanning) return
    const onMove = (e: MouseEvent) => {
      const s = panStart.current
      if (!s) return
      setTransform({
        x: s.tx + (e.clientX - s.x),
        y: s.ty + (e.clientY - s.y),
        k: transformRef.current.k,
      })
    }
    const onUp = () => {
      setIsPanning(false)
      panStart.current = null
    }
    window.addEventListener("mousemove", onMove)
    window.addEventListener("mouseup", onUp)
    return () => {
      window.removeEventListener("mousemove", onMove)
      window.removeEventListener("mouseup", onUp)
    }
  }, [isPanning])

  const onNodeClick = (e: React.MouseEvent, n: SimNode) => {
    e.stopPropagation()
    if (e.detail >= 2) {
      router.push(`/datasets/${n.slug}`)
      return
    }
    onSelect(n.slug === selectedSlug ? null : n.slug)
  }

  const onNodeEnter = (e: React.MouseEvent, n: SimNode) => {
    setHoverId(n.id)
    const rect = (svgRef.current as SVGSVGElement).getBoundingClientRect()
    setHoverPos({
      x: e.clientX - rect.left,
      y: e.clientY - rect.top,
    })
  }

  const onNodeLeave = (n: SimNode) => {
    setHoverId((curr) => (curr === n.id ? null : curr))
    setHoverPos(null)
  }

  // --- render data ----------------------------------------------------------
  const t = transformState
  const showEdges = transformState.k > 1.2 || true // always on for modest dataset sizes
  const visibleNodes = nodesRef.current
  const visibleEdges = edgesRef.current
  const hoveredNode = hoverId
    ? visibleNodes.find((n) => n.id === hoverId) ?? null
    : null
  const selectedNeighbors =
    selectedId !== null ? neighborMap.get(selectedId) ?? new Set() : null

  return (
    <div ref={containerRef} className="relative h-full w-full overflow-hidden">
      <svg
        ref={svgRef}
        width="100%"
        height="100%"
        className={isPanning ? "cursor-grabbing" : "cursor-grab"}
        onWheel={onWheel}
        onMouseDown={onMouseDownEmpty}
      >
        <defs>
          <linearGradient
            id="modality-mix"
            x1="0"
            y1="0"
            x2="1"
            y2="1"
          >
            <stop offset="0%" stopColor="#5EEAD4" />
            <stop offset="55%" stopColor="#A78BFA" />
            <stop offset="100%" stopColor="#F472B6" />
          </linearGradient>
        </defs>
        <g transform={`translate(${t.x}, ${t.y}) scale(${t.k})`}>
          {showEdges ? (
            <g>
              {visibleEdges.map((e, i) => {
                const s = e.source as SimNode
                const tg = e.target as SimNode
                if (
                  s.x == null ||
                  s.y == null ||
                  tg.x == null ||
                  tg.y == null
                )
                  return null
                if (
                  !aabbIntersectsViewport(
                    s.x,
                    s.y,
                    tg.x,
                    tg.y,
                    transformRef.current,
                    bounds.width,
                    bounds.height
                  )
                )
                  return null

                const style = EDGE_COLOR[e.kind]
                const isConnectedToSelected =
                  selectedId !== null &&
                  (s.id === selectedId || tg.id === selectedId)
                const isUnrelatedToSelection =
                  selectedId !== null && !isConnectedToSelected
                const opacity = isUnrelatedToSelection
                  ? 0.05
                  : isConnectedToSelected
                    ? 1
                    : style.opacity
                const strokeWidth =
                  Math.max(0.4, e.weight * 1.5) *
                  (isConnectedToSelected ? 1.6 : 1)
                return (
                  <line
                    key={`e-${i}`}
                    x1={s.x}
                    y1={s.y}
                    x2={tg.x}
                    y2={tg.y}
                    stroke={style.stroke}
                    strokeOpacity={opacity}
                    strokeWidth={strokeWidth}
                    strokeLinecap="round"
                  />
                )
              })}
            </g>
          ) : null}

          <g>
            {visibleNodes.map((n) => {
              if (n.x == null || n.y == null) return null
              const r = nodeRadius(n)
              const isSelected = selectedId === n.id
              const isFocused = focusedId === n.id
              const isHover = hoverId === n.id
              const isHighlighted = highlightedSlugs?.has(n.slug) ?? false
              const isNeighborOfSelected =
                selectedNeighbors?.has(n.id) ?? false
              const isUnrelatedToSelection =
                selectedId !== null && !isSelected && !isNeighborOfSelected
              const isUnrelatedToHighlight =
                highlightedSlugs &&
                highlightedSlugs.size > 0 &&
                !isHighlighted

              const opacity =
                isUnrelatedToSelection || isUnrelatedToHighlight ? 0.18 : 1
              const stroke =
                isHover || isSelected || isFocused || isHighlighted
                  ? "var(--accent)"
                  : "rgba(255,255,255,0.08)"
              const strokeWidth = isSelected
                ? 3
                : isHover || isHighlighted
                  ? 2
                  : isNeighborOfSelected
                    ? 1.5
                    : 1

              return (
                <g
                  key={n.id}
                  transform={`translate(${n.x}, ${n.y})`}
                  className={isHighlighted ? "animate-pulse-glow" : ""}
                >
                  <circle
                    r={r}
                    fill={nodeColor(n.modality)}
                    fillOpacity={opacity}
                    stroke={stroke}
                    strokeWidth={strokeWidth}
                    style={{ cursor: "pointer", transition: "stroke-width 0.12s" }}
                    onClick={(e) => onNodeClick(e, n)}
                    onMouseEnter={(e) => onNodeEnter(e, n)}
                    onMouseLeave={() => onNodeLeave(n)}
                  />
                  {transformState.k > 0.9 ? (
                    <text
                      y={r + 12}
                      textAnchor="middle"
                      style={{
                        pointerEvents: "none",
                        fontSize: 10,
                        fill:
                          isHover || isSelected || isFocused
                            ? "var(--text-primary)"
                            : "var(--text-secondary)",
                        opacity: opacity * 0.9,
                      }}
                      className="font-mono"
                    >
                      {truncate(n.label, 24)}
                    </text>
                  ) : null}
                </g>
              )
            })}
          </g>
        </g>
      </svg>

      <AnimatePresence>
        {hoveredNode && hoverPos ? (
          <motion.div
            key="tooltip"
            initial={{ opacity: 0, scale: 0.95 }}
            animate={{ opacity: 1, scale: 1 }}
            exit={{ opacity: 0, scale: 0.95 }}
            transition={{ duration: 0.1, ease: "easeOut" }}
            className="bg-overlay border-subtle text-primary text-caption pointer-events-none absolute z-10 rounded-md border p-3 shadow-lg"
            style={{
              left: Math.min(hoverPos.x + 14, bounds.width - 280),
              top: Math.min(hoverPos.y + 14, bounds.height - 100),
              maxWidth: 280,
            }}
          >
            <div className="font-medium leading-tight">{hoveredNode.label}</div>
            {hoveredNode.description ? (
              <div className="text-tertiary text-micro mt-1 line-clamp-2">
                {hoveredNode.description}
              </div>
            ) : null}
            <div className="mt-2">
              <Badge variant="neutral" className="gap-1.5">
                <span
                  aria-hidden="true"
                  className="size-2 shrink-0 rounded-full"
                  style={{
                    background:
                      hoveredNode.modality === "multimodal"
                        ? "linear-gradient(135deg,#5EEAD4,#A78BFA,#F472B6)"
                        : MODALITY_COLOR[hoveredNode.modality],
                  }}
                />
                {hoveredNode.modality}
              </Badge>
            </div>
          </motion.div>
        ) : null}
      </AnimatePresence>
    </div>
  )
}

function truncate(s: string, max: number): string {
  return s.length <= max ? s : `${s.slice(0, max - 1)}…`
}

function aabbIntersectsViewport(
  x1: number,
  y1: number,
  x2: number,
  y2: number,
  t: { x: number; y: number; k: number },
  w: number,
  h: number
): boolean {
  // Convert world coords to screen coords
  const sx1 = x1 * t.k + t.x
  const sy1 = y1 * t.k + t.y
  const sx2 = x2 * t.k + t.x
  const sy2 = y2 * t.k + t.y
  const minX = Math.min(sx1, sx2) - EDGE_VISIBLE_MARGIN
  const minY = Math.min(sy1, sy2) - EDGE_VISIBLE_MARGIN
  const maxX = Math.max(sx1, sx2) + EDGE_VISIBLE_MARGIN
  const maxY = Math.max(sy1, sy2) + EDGE_VISIBLE_MARGIN
  return !(maxX < 0 || minX > w || maxY < 0 || minY > h)
}

function computeClusterCenters(
  mode: ClusterMode,
  nodes: SimNode[],
  meta: Map<string, { tagKey?: string; sourceKey?: string }>,
  width: number,
  height: number
): Map<string, [number, number]> {
  const keys = new Set<string>()
  for (const n of nodes) {
    if (mode === "modality") keys.add(n.modality)
    else if (mode === "tag") keys.add(meta.get(n.id)?.tagKey ?? "_")
    else if (mode === "source") keys.add(meta.get(n.id)?.sourceKey ?? "_")
  }
  const arr = Array.from(keys)
  const cx = width / 2
  const cy = height / 2
  const r = Math.min(width, height) * 0.32
  const out = new Map<string, [number, number]>()
  arr.forEach((k, i) => {
    const angle = (i / arr.length) * 2 * Math.PI - Math.PI / 2
    out.set(k, [cx + Math.cos(angle) * r, cy + Math.sin(angle) * r])
  })
  return out
}
