import { ImageResponse } from "next/og"

import { getDatasetBySlug } from "@/lib/data"
import type { Dataset } from "@/lib/types"
import { formatBytes, formatNumber } from "@/lib/utils"

export const runtime = "edge"

const SIZE = { width: 1200, height: 630 } as const

export async function GET(request: Request) {
  const { searchParams } = new URL(request.url)
  const type = searchParams.get("type")
  const slug = searchParams.get("slug")

  if (slug && type !== "homepage") {
    const dataset = await getDatasetBySlug(slug)
    if (dataset) {
      return new ImageResponse(<DatasetOG dataset={dataset} />, SIZE)
    }
  }

  return new ImageResponse(<HomepageOG />, SIZE)
}

function ConstellationMark({ size = 24 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 20 20" fill="none">
      <line
        x1="10"
        y1="4"
        x2="4"
        y2="16"
        stroke="#5EEAD4"
        strokeWidth={0.75}
        strokeOpacity={0.6}
      />
      <line
        x1="10"
        y1="4"
        x2="16"
        y2="16"
        stroke="#5EEAD4"
        strokeWidth={0.75}
        strokeOpacity={0.6}
      />
      <line
        x1="4"
        y1="16"
        x2="16"
        y2="16"
        stroke="#5EEAD4"
        strokeWidth={0.75}
        strokeOpacity={0.6}
      />
      <circle cx="10" cy="4" r="2" fill="#5EEAD4" />
      <circle cx="4" cy="16" r="2" fill="#5EEAD4" />
      <circle cx="16" cy="16" r="2" fill="#5EEAD4" />
    </svg>
  )
}

function Wordmark({ fontSize = 32 }: { fontSize?: number }) {
  return (
    <div
      style={{
        display: "flex",
        alignItems: "center",
        gap: 14,
        fontSize,
        fontWeight: 600,
        letterSpacing: "-0.02em",
      }}
    >
      <ConstellationMark size={Math.round(fontSize)} />
      <div style={{ display: "flex" }}>
        <span style={{ color: "#F5F7FA" }}>data</span>
        <span style={{ color: "#5EEAD4" }}>crawlr</span>
      </div>
    </div>
  )
}

function Pill({ children }: { children: React.ReactNode }) {
  return (
    <div
      style={{
        display: "flex",
        alignItems: "center",
        backgroundColor: "rgba(255,255,255,0.05)",
        borderWidth: 1,
        borderStyle: "solid",
        borderColor: "rgba(255,255,255,0.08)",
        borderRadius: 999,
        padding: "8px 18px",
        color: "#A0A7B4",
        fontSize: 22,
        fontWeight: 500,
      }}
    >
      {children}
    </div>
  )
}

function truncate(s: string, max: number): string {
  if (s.length <= max) return s
  return `${s.slice(0, max - 1).trimEnd()}…`
}

function DatasetOG({ dataset }: { dataset: Dataset }) {
  const description = truncate(dataset.description, 200)
  const name = truncate(dataset.name, 60)

  return (
    <div
      style={{
        width: "100%",
        height: "100%",
        display: "flex",
        backgroundColor: "#07080A",
        position: "relative",
        fontFamily:
          'system-ui, -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif',
      }}
    >
      <div
        style={{
          position: "absolute",
          inset: 0,
          backgroundImage:
            "radial-gradient(ellipse at top right, rgba(94, 234, 212, 0.12) 0%, rgba(94, 234, 212, 0) 60%)",
          display: "flex",
        }}
      />
      <div
        style={{
          position: "relative",
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
          width: "100%",
          height: "100%",
          padding: 64,
        }}
      >
        <Wordmark />

        <div style={{ display: "flex", flexDirection: "column", gap: 28 }}>
          <div
            style={{
              display: "flex",
              fontSize: 72,
              fontWeight: 600,
              color: "#F5F7FA",
              letterSpacing: "-0.02em",
              lineHeight: 1.05,
              maxWidth: 1040,
            }}
          >
            {name}
          </div>
          <div style={{ display: "flex", gap: 12, flexWrap: "wrap" }}>
            <Pill>{dataset.modality}</Pill>
            <Pill>{formatNumber(dataset.size.rows)} rows</Pill>
            <Pill>{formatBytes(dataset.size.bytes)}</Pill>
            <Pill>{dataset.license}</Pill>
          </div>
        </div>

        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "flex-end",
            gap: 48,
          }}
        >
          <div
            style={{
              display: "flex",
              fontSize: 26,
              color: "#A0A7B4",
              lineHeight: 1.4,
              maxWidth: 920,
            }}
          >
            {description}
          </div>
          <div style={{ display: "flex" }}>
            <ConstellationMark size={64} />
          </div>
        </div>
      </div>
    </div>
  )
}

function HomepageOG() {
  return (
    <div
      style={{
        width: "100%",
        height: "100%",
        display: "flex",
        backgroundColor: "#07080A",
        position: "relative",
        fontFamily:
          'system-ui, -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif',
      }}
    >
      <div
        style={{
          position: "absolute",
          inset: 0,
          backgroundImage:
            "radial-gradient(ellipse at top, #1A2238 0%, #07080A 60%)",
          display: "flex",
        }}
      />
      <div
        style={{
          position: "relative",
          display: "flex",
          flexDirection: "column",
          justifyContent: "center",
          padding: 96,
          width: "100%",
          gap: 24,
        }}
      >
        <Wordmark fontSize={48} />
        <div
          style={{
            display: "flex",
            fontSize: 88,
            fontWeight: 600,
            color: "#F5F7FA",
            letterSpacing: "-0.02em",
            lineHeight: 1.05,
            marginTop: 32,
            maxWidth: 1000,
          }}
        >
          The dataset intelligence layer.
        </div>
        <div
          style={{
            display: "flex",
            color: "#A0A7B4",
            fontSize: 28,
            lineHeight: 1.4,
            maxWidth: 920,
          }}
        >
          Semantic search across HuggingFace, Kaggle, GitHub, and research
          papers.
        </div>
      </div>
    </div>
  )
}
