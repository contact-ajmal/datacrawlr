import type { Metadata } from "next"
import { Loader2, Search } from "lucide-react"

import { Wordmark } from "@/components/brand/Wordmark"
import { HeroCard, StandardCard, WhisperCard } from "@/components/shared/Cards"
import { Kbd } from "@/components/shared/Kbd"
import { MotionSamples } from "@/components/styleguide/MotionSamples"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

export const metadata: Metadata = {
  title: "Style Guide — Datacrawlr",
  robots: { index: false, follow: false },
}

const TOC: { id: string; label: string }[] = [
  { id: "brand", label: "Brand" },
  { id: "colors", label: "Color tokens" },
  { id: "typography", label: "Typography" },
  { id: "buttons", label: "Buttons" },
  { id: "inputs", label: "Inputs" },
  { id: "badges", label: "Badges" },
  { id: "cards", label: "Cards" },
  { id: "kbd", label: "Keyboard" },
  { id: "motion", label: "Motion" },
]

const SURFACE_TOKENS = [
  { name: "bg-base", cssVar: "--bg-base", hex: "#07080A" },
  { name: "bg-elevated", cssVar: "--bg-elevated", hex: "#0E1014" },
  { name: "bg-overlay", cssVar: "--bg-overlay", hex: "#14171D" },
  { name: "border-subtle", cssVar: "--border-subtle", hex: "#1F232B" },
  { name: "border-strong", cssVar: "--border-strong", hex: "#2A2F38" },
]

const TEXT_TOKENS = [
  { name: "text-primary", cssVar: "--text-primary", hex: "#F5F7FA" },
  { name: "text-secondary", cssVar: "--text-secondary", hex: "#A0A7B4" },
  { name: "text-tertiary", cssVar: "--text-tertiary", hex: "#5E6573" },
]

const SEMANTIC_TOKENS = [
  { name: "accent", cssVar: "--accent", hex: "#5EEAD4" },
  { name: "warn", cssVar: "--warn", hex: "#FBBF24" },
  { name: "danger", cssVar: "--danger", hex: "#F87171" },
  { name: "success", cssVar: "--success", hex: "#34D399" },
]

const TYPE_SCALE: { name: string; size: string; sample: string; mono?: boolean }[] = [
  { name: "display", size: "72px", sample: "Find the right dataset, faster than ever." },
  { name: "h1", size: "56px", sample: "Find the right dataset, faster than ever." },
  { name: "h2", size: "36px", sample: "Lorem ipsum dolor sit amet, consectetur adipiscing elit." },
  { name: "h3", size: "28px", sample: "Lorem ipsum dolor sit amet, consectetur adipiscing elit." },
  { name: "h4", size: "22px", sample: "Lorem ipsum dolor sit amet, consectetur adipiscing elit." },
  { name: "lead", size: "18px", sample: "Lorem ipsum dolor sit amet, consectetur adipiscing elit." },
  { name: "body", size: "16px", sample: "Lorem ipsum dolor sit amet, consectetur adipiscing elit, sed do eiusmod tempor incididunt." },
  { name: "caption", size: "13px", sample: "Lorem ipsum dolor sit amet, consectetur adipiscing elit." },
  { name: "micro", size: "12px", sample: "Lorem ipsum dolor sit amet." },
  { name: "mono / body", size: "16px", sample: "const dataset = await getDatasetBySlug(slug)", mono: true },
  { name: "mono / caption", size: "13px", sample: "1.8M rows · 540 MB · CC-BY-SA-3.0", mono: true },
]

export default function StyleguidePage() {
  return (
    <div className="bg-base min-h-screen">
      <div className="border-subtle text-tertiary border-y py-2 text-center text-caption">
        This page is for development only. It will not be linked from production
        navigation.
      </div>
      <div className="grid grid-cols-1 md:grid-cols-[14rem_1fr]">
        <aside className="border-subtle sticky top-0 hidden h-screen self-start overflow-y-auto border-r px-6 py-12 md:block">
          <div className="text-tertiary text-micro mb-3 font-mono uppercase tracking-wider">
            On this page
          </div>
          <nav className="flex flex-col gap-1">
            {TOC.map((item) => (
              <a
                key={item.id}
                href={`#${item.id}`}
                className="text-secondary hover:text-primary text-caption rounded px-2 py-1 transition-colors"
              >
                {item.label}
              </a>
            ))}
          </nav>
        </aside>

        <main className="mx-auto w-full max-w-4xl px-8 py-16">
          <div className="mb-16">
            <Wordmark size="md" />
            <h1 className="text-h1 mt-8 font-semibold">Datacrawlr style guide</h1>
            <p className="text-secondary text-lead mt-4 max-w-2xl">
              A visual reference for the design system — tokens, primitives,
              compositions, and motion language.
            </p>
          </div>

          <BrandSection />
          <ColorSection />
          <TypographySection />
          <ButtonsSection />
          <InputsSection />
          <BadgesSection />
          <CardsSection />
          <KbdSection />
          <MotionSection />
        </main>
      </div>
    </div>
  )
}

function SectionHeader({ id, title, sub }: { id: string; title: string; sub?: string }) {
  return (
    <div className="border-subtle mb-8 flex items-baseline gap-3 border-b pb-3">
      <h2 id={id} className="text-h3 scroll-mt-12 font-semibold">
        {title}
      </h2>
      {sub ? <span className="text-tertiary text-caption">{sub}</span> : null}
    </div>
  )
}

function Section({ id, title, sub, children }: {
  id: string
  title: string
  sub?: string
  children: React.ReactNode
}) {
  return (
    <section className="my-24">
      <SectionHeader id={id} title={title} sub={sub} />
      {children}
    </section>
  )
}

function BrandSection() {
  return (
    <Section id="brand" title="Brand">
      <div className="flex flex-col gap-12">
        {[
          { size: "lg" as const, label: "Display" },
          { size: "md" as const, label: "Section" },
          { size: "sm" as const, label: "Inline" },
        ].map(({ size, label }) => (
          <div key={size} className="flex flex-col gap-2">
            <Wordmark size={size} />
            <p className="text-tertiary text-caption font-mono">{label}</p>
          </div>
        ))}
      </div>
    </Section>
  )
}

function Swatch({ name, cssVar, hex }: { name: string; cssVar: string; hex: string }) {
  return (
    <div className="flex flex-col gap-2">
      <div
        className="border-subtle h-20 w-20 rounded-md border"
        style={{ backgroundColor: `var(${cssVar})` }}
      />
      <div className="text-caption font-mono leading-tight">
        <div className="text-primary">{name}</div>
        <div className="text-tertiary">{hex}</div>
      </div>
    </div>
  )
}

function ColorSection() {
  return (
    <Section id="colors" title="Color tokens" sub="dark mode values">
      <div className="space-y-10">
        <div>
          <h3 className="text-h4 text-secondary mb-4 font-medium">Surfaces</h3>
          <div className="flex flex-wrap gap-6">
            {SURFACE_TOKENS.map((t) => (
              <Swatch key={t.name} {...t} />
            ))}
          </div>
        </div>
        <div>
          <h3 className="text-h4 text-secondary mb-4 font-medium">Text</h3>
          <div className="flex flex-wrap gap-6">
            {TEXT_TOKENS.map((t) => (
              <Swatch key={t.name} {...t} />
            ))}
          </div>
        </div>
        <div>
          <h3 className="text-h4 text-secondary mb-4 font-medium">Semantic</h3>
          <div className="flex flex-wrap gap-6">
            {SEMANTIC_TOKENS.map((t) => (
              <Swatch key={t.name} {...t} />
            ))}
          </div>
        </div>
      </div>
    </Section>
  )
}

const TYPE_CLASS: Record<string, string> = {
  display: "text-display tracking-tight",
  h1: "text-h1 tracking-tight",
  h2: "text-h2 tracking-tight",
  h3: "text-h3",
  h4: "text-h4",
  lead: "text-lead",
  body: "text-body",
  caption: "text-caption",
  micro: "text-micro",
  "mono / body": "text-body font-mono",
  "mono / caption": "text-caption font-mono",
}

function TypographySection() {
  return (
    <Section id="typography" title="Typography scale">
      <div className="border-subtle border-t">
        {TYPE_SCALE.map((row) => (
          <div
            key={row.name}
            className="border-subtle flex flex-col gap-3 border-b py-4 md:flex-row md:items-baseline md:gap-6"
          >
            <div className="text-tertiary w-28 shrink-0 font-mono text-caption">{row.name}</div>
            <div className="text-tertiary w-16 shrink-0 font-mono text-caption">{row.size}</div>
            <div className={TYPE_CLASS[row.name]}>{row.sample}</div>
          </div>
        ))}
      </div>
    </Section>
  )
}

function ButtonsSection() {
  const variants = ["default", "secondary", "ghost", "outline", "destructive"] as const
  return (
    <Section id="buttons" title="Buttons">
      <div className="space-y-6">
        {variants.map((variant) => (
          <div key={variant} className="flex flex-col gap-3">
            <div className="text-tertiary text-caption font-mono">{variant}</div>
            <div className="flex flex-wrap items-center gap-3">
              <Button variant={variant} size="sm">
                Small
              </Button>
              <Button variant={variant}>Default</Button>
              <Button variant={variant} size="lg">
                Large
              </Button>
              <Button variant={variant} disabled>
                Disabled
              </Button>
              <Button variant={variant} disabled>
                <Loader2 className="animate-spin" />
                Loading
              </Button>
            </div>
          </div>
        ))}
      </div>
    </Section>
  )
}

function InputsSection() {
  return (
    <Section id="inputs" title="Inputs">
      <div className="flex max-w-md flex-col gap-4">
        <div>
          <Label>Default</Label>
          <Input placeholder="Default input" />
        </div>
        <div>
          <Label>Focused (auto-focus)</Label>
          <Input placeholder="This input is focused" autoFocus />
        </div>
        <div>
          <Label>Leading icon</Label>
          <div className="relative">
            <Search
              className="text-tertiary pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2"
              aria-hidden="true"
            />
            <Input placeholder="Search datasets..." className="pl-9" />
          </div>
        </div>
        <div>
          <Label>Trailing kbd hint</Label>
          <div className="relative">
            <Input placeholder="Quick search" className="pr-14" />
            <Kbd className="absolute right-2 top-1/2 -translate-y-1/2">⌘K</Kbd>
          </div>
        </div>
        <div>
          <Label>Error</Label>
          <Input placeholder="Invalid value" aria-invalid={true} defaultValue="not-an-email" />
        </div>
      </div>
    </Section>
  )
}

function Label({ children }: { children: React.ReactNode }) {
  return <div className="text-tertiary text-caption mb-1.5 font-mono">{children}</div>
}

function BadgesSection() {
  return (
    <Section id="badges" title="Badges">
      <div className="flex flex-wrap gap-3">
        <Badge>92% match</Badge>
        <Badge variant="neutral">tabular</Badge>
        <Badge variant="warn">PII risk</Badge>
        <Badge variant="danger">Deprecated</Badge>
        <Badge variant="success">Verified</Badge>
      </div>
    </Section>
  )
}

function CardsSection() {
  return (
    <Section id="cards" title="Cards">
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <CardSample as={WhisperCard} kind="WhisperCard" />
        <CardSample as={StandardCard} kind="StandardCard" />
        <CardSample as={HeroCard} kind="HeroCard" />
      </div>
    </Section>
  )
}

function CardSample({
  as: Card,
  kind,
}: {
  as: React.ComponentType<React.ComponentPropsWithoutRef<"div">>
  kind: string
}) {
  return (
    <Card>
      <div className="flex flex-col gap-3">
        <div className="text-tertiary text-micro font-mono uppercase tracking-wider">{kind}</div>
        <div className="text-h4 font-semibold">WikiText-103-Refined</div>
        <p className="text-secondary text-caption">
          A re-tokenized, deduplicated take on the classic WikiText-103 long-form
          prose corpus.
        </p>
        <div className="flex flex-wrap gap-2">
          <Badge variant="neutral">language-modeling</Badge>
          <Badge variant="neutral">wikipedia</Badge>
          <Badge variant="neutral">long-context</Badge>
        </div>
        <div className="text-tertiary text-micro font-mono">
          1.8M rows · 540 MB · CC-BY-SA-3.0
        </div>
      </div>
    </Card>
  )
}

function KbdSection() {
  return (
    <Section id="kbd" title="Keyboard">
      <div className="flex flex-wrap items-center gap-3">
        <Kbd>⌘K</Kbd>
        <Kbd>/</Kbd>
        <Kbd>Esc</Kbd>
        <Kbd>↵</Kbd>
        <Kbd>↑</Kbd>
        <Kbd>↓</Kbd>
        <span className="inline-flex items-center gap-1">
          <Kbd>g</Kbd>
          <Kbd>h</Kbd>
        </span>
      </div>
    </Section>
  )
}

function MotionSection() {
  return (
    <Section id="motion" title="Motion">
      <MotionSamples />
    </Section>
  )
}
