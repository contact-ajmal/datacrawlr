"use client"

import { useState } from "react"
import { AnimatePresence, motion } from "framer-motion"

import { DatasetAISummary } from "@/components/dataset/DatasetAISummary"
import { DatasetMetricsGrid } from "@/components/dataset/DatasetMetricsGrid"
import { DatasetRail } from "@/components/dataset/DatasetRail"
import {
  type DatasetTab,
  DatasetTabs,
} from "@/components/dataset/DatasetTabs"
import { MarkdownBlock } from "@/components/dataset/MarkdownBlock"
import {
  deriveInsights,
  paddedAISummary,
} from "@/lib/dataset-derivations"
import type { Dataset } from "@/lib/types"

interface DatasetDetailClientProps {
  dataset: Dataset
  related: Dataset[]
}

export function DatasetDetailClient({
  dataset,
  related,
}: DatasetDetailClientProps) {
  const [activeTab, setActiveTab] = useState<DatasetTab>("overview")
  const insights = deriveInsights(dataset)
  const summary = paddedAISummary(dataset)

  return (
    <div className="mx-auto max-w-7xl px-4 pb-24 pt-8 md:px-6">
      <div className="grid grid-cols-1 gap-8 lg:grid-cols-12">
        <main className="lg:col-span-8">
          <DatasetTabs active={activeTab} onChange={setActiveTab} />
          <div className="pt-8">
            <AnimatePresence mode="wait">
              <motion.div
                key={activeTab}
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -4 }}
                transition={{
                  duration: activeTab === "overview" ? 0.18 : 0.18,
                  ease: "easeOut",
                }}
              >
                {activeTab === "overview" ? (
                  <OverviewContent
                    dataset={dataset}
                    summary={summary}
                    insights={insights}
                  />
                ) : (
                  <PlaceholderTab tab={activeTab} />
                )}
              </motion.div>
            </AnimatePresence>
          </div>
        </main>

        <div className="lg:col-span-4">
          <DatasetRail dataset={dataset} related={related} />
        </div>
      </div>
    </div>
  )
}

function OverviewContent({
  dataset,
  summary,
  insights,
}: {
  dataset: Dataset
  summary: string
  insights: string[]
}) {
  return (
    <>
      <DatasetAISummary summary={summary} insights={insights} />
      <DatasetMetricsGrid dataset={dataset} />
      <section className="mt-12">
        <MarkdownBlock content={dataset.longDescription} />
      </section>
    </>
  )
}

function PlaceholderTab({ tab }: { tab: DatasetTab }) {
  return (
    <div className="border-subtle text-tertiary text-caption rounded-xl border border-dashed px-6 py-16 text-center">
      <span className="font-mono uppercase tracking-wider">{tab}</span> tab
      coming in a later phase.
    </div>
  )
}
