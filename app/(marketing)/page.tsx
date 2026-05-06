import { Wordmark } from "@/components/brand/Wordmark"

export default function Home() {
  return (
    <main className="bg-hero-gradient min-h-screen">
      <div className="mx-auto flex min-h-screen max-w-5xl flex-col items-start justify-center gap-12 px-8 py-24">
        <Wordmark size="lg" />
        <div className="flex max-w-2xl flex-col gap-4">
          <p className="text-secondary text-lead">
            The dataset intelligence layer.
          </p>
          <p className="text-tertiary text-body">
            Semantic search across HuggingFace, Kaggle, GitHub, and research
            papers — with AI summaries that tell you what to actually use.
          </p>
        </div>
        <div className="flex items-center gap-6">
          <Wordmark size="md" />
          <Wordmark size="sm" />
        </div>
      </div>
    </main>
  )
}
