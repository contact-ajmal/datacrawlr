"use client"

import { CountUp } from "@/components/marketing/CountUp"

interface NumericStat {
  value: number
  format: (n: number) => string
  label: string
}

interface TextStat {
  text: string
  label: string
}

const STATS: (NumericStat | TextStat)[] = [
  {
    value: 147_000,
    format: (n) => `${Math.round(n / 1_000)}K+`,
    label: "Datasets indexed",
  },
  {
    value: 23,
    format: (n) => Math.round(n).toString(),
    label: "Sources",
  },
  {
    value: 4_200_000,
    format: (n) => `${(n / 1_000_000).toFixed(1)}M`,
    label: "Relations mapped",
  },
  {
    text: "Hourly",
    label: "Update frequency",
  },
]

export function StatsStrip() {
  return (
    <section className="border-subtle bg-base border-y py-12">
      <div className="mx-auto max-w-7xl px-6">
        <div className="grid grid-cols-2 gap-8 md:grid-cols-4">
          {STATS.map((stat) => (
            <div key={stat.label} className="flex flex-col">
              <div className="text-h2 text-primary font-mono font-medium tabular-nums">
                {"text" in stat ? (
                  stat.text
                ) : (
                  <CountUp value={stat.value} format={stat.format} />
                )}
              </div>
              <div className="text-tertiary text-micro mt-1 uppercase tracking-widest">
                {stat.label}
              </div>
            </div>
          ))}
        </div>
      </div>
    </section>
  )
}
