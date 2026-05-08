"use client"

import { type FormEvent, useState } from "react"
import { useRouter } from "next/navigation"
import { motion } from "framer-motion"
import { ArrowRight, Search } from "lucide-react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"

const SUGGESTIONS = [
  "medical imaging",
  "financial time series",
  "code completion",
  "low-resource languages",
  "multimodal video",
]

const LINE_1 = "Find the right dataset,".split(" ")
const LINE_2 = "faster than ever.".split(" ")
const WORD_DELAY = 0.03
const LINE_2_OFFSET = 0.05

export function Hero() {
  const router = useRouter()
  const [query, setQuery] = useState("")

  const onSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const q = query.trim()
    if (!q) return
    router.push(`/search?q=${encodeURIComponent(q)}`)
  }

  return (
    <section className="bg-hero-gradient relative flex min-h-[85vh] items-center justify-center overflow-hidden px-6 py-24">
      <Orb size={400} top="8%" left="6%" delay={0} duration={14} opacity={0.07} />
      <Orb size={300} top="62%" left="68%" delay={2.5} duration={16} opacity={0.06} />
      <Orb size={250} top="18%" left="72%" delay={5} duration={12} opacity={0.05} />

      <div className="relative z-10 mx-auto max-w-3xl text-center">
        <motion.p
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.4, ease: "easeOut" }}
          className="text-tertiary text-micro font-medium uppercase tracking-[0.2em]"
        >
          Dataset intelligence layer
        </motion.p>

        <h1
          className="mt-6 font-semibold tracking-tight"
          style={{
            fontSize: "clamp(2.5rem, 5vw, 4.5rem)",
            lineHeight: 1.1,
            letterSpacing: "-0.02em",
          }}
        >
          <div>
            {LINE_1.map((word, i) => (
              <motion.span
                key={`l1-${i}`}
                initial={{ opacity: 0, y: 16 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{
                  duration: 0.4,
                  delay: 0.1 + i * WORD_DELAY,
                  ease: "easeOut",
                }}
                className="inline-block"
              >
                {word}
                {i < LINE_1.length - 1 ? " " : ""}
              </motion.span>
            ))}
          </div>
          <div className="text-accent">
            {LINE_2.map((word, i) => (
              <motion.span
                key={`l2-${i}`}
                initial={{ opacity: 0, y: 16 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{
                  duration: 0.4,
                  delay: 0.1 + LINE_2_OFFSET + (LINE_1.length + i) * WORD_DELAY,
                  ease: "easeOut",
                }}
                className="inline-block"
              >
                {word}
                {i < LINE_2.length - 1 ? " " : ""}
              </motion.span>
            ))}
          </div>
        </h1>

        <motion.p
          initial={{ opacity: 0, y: 16 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.5, delay: 0.5, ease: "easeOut" }}
          className="text-secondary text-lead mx-auto mt-6 max-w-2xl"
        >
          Semantic search across HuggingFace, Kaggle, GitHub, and research papers
          — with AI summaries that tell you what to actually use.
        </motion.p>

        <motion.form
          onSubmit={onSubmit}
          initial={{ opacity: 0, y: 16 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.5, delay: 0.65, ease: "easeOut" }}
          className="mt-10"
        >
          <div className="bg-elevated border-subtle focus-within:border-accent focus-within:ring-accent-glow flex h-16 items-center gap-2 rounded-xl border p-2 transition-all duration-150 focus-within:ring-2">
            <Search
              className="text-tertiary ml-3 size-5 shrink-0"
              aria-hidden="true"
            />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Find datasets for anything…"
              aria-label="Search datasets"
              data-primary-search="true"
              className="text-primary text-lead placeholder:text-tertiary flex-1 border-0 bg-transparent outline-none focus:ring-0"
            />
            <Button type="submit" size="lg" className="h-12 px-6">
              Search
              <ArrowRight className="size-4" aria-hidden="true" />
            </Button>
          </div>
        </motion.form>

        <motion.div
          initial={{ opacity: 0, y: 16 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.5, delay: 0.8, ease: "easeOut" }}
          className="mt-6 flex flex-col items-center gap-2"
        >
          <span className="text-tertiary text-micro font-mono uppercase tracking-wider">
            Try
          </span>
          <div className="flex flex-wrap justify-center gap-2">
            {SUGGESTIONS.map((s) => (
              <motion.button
                key={s}
                type="button"
                whileTap={{ scale: 0.96 }}
                onClick={() => setQuery(s)}
                className="cursor-pointer"
                aria-label={`Try search: ${s}`}
              >
                <Badge variant="neutral" className="hover:border-strong">
                  {s}
                </Badge>
              </motion.button>
            ))}
          </div>
        </motion.div>
      </div>
    </section>
  )
}

function Orb({
  size,
  top,
  left,
  delay,
  duration,
  opacity,
}: {
  size: number
  top: string
  left: string
  delay: number
  duration: number
  opacity: number
}) {
  return (
    <motion.div
      aria-hidden="true"
      className="bg-accent pointer-events-none absolute rounded-full blur-3xl"
      style={{ width: size, height: size, top, left, opacity }}
      animate={{ y: [0, -30, 0] }}
      transition={{
        duration,
        ease: "easeInOut",
        repeat: Infinity,
        delay,
      }}
    />
  )
}
