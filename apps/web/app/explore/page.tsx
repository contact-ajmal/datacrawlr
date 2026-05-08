import type { Metadata } from "next"

import { ExploreEntry } from "@/components/explore/ExploreEntry"

export const metadata: Metadata = {
  title: "Explore",
  description:
    "Constellation view of every dataset in the index, with relationships between them.",
  openGraph: {
    title: "Explore · Datacrawlr",
    description:
      "Constellation view of every dataset in the index, with relationships between them.",
  },
}

export default function ExplorePage() {
  return <ExploreEntry />
}
