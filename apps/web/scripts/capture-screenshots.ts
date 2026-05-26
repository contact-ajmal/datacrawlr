/*
 * Captures every PNG the marketing site references from the live product.
 *
 * USAGE
 *   1. Run the backend with real crawled data (see public/screenshots/SCREENSHOTS.md).
 *   2. `npx playwright install chromium` (once per machine).
 *   3. `pnpm dev` (the script targets http://localhost:3000 by default;
 *      override with MARKETING_SITE_URL).
 *   4. `pnpm capture:screenshots`.
 *
 * Each entry in MANIFEST navigates to a route at a specified viewport,
 * waits for a content selector, and screenshots the visible viewport into
 * public/screenshots/<filename>.png. The selectors are deliberately loose
 * ("h1", "main") so the script works against the production layout
 * without coupling to a specific class name — tighten them if you start
 * capturing during content streaming.
 */

import { mkdir } from "node:fs/promises"
import { dirname, join, resolve } from "node:path"
import { fileURLToPath } from "node:url"

import { chromium } from "playwright"

const __dirname = dirname(fileURLToPath(import.meta.url))
const PROJECT_ROOT = resolve(__dirname, "..")
const OUT_DIR = join(PROJECT_ROOT, "public", "screenshots")

const SITE_URL = process.env.MARKETING_SITE_URL ?? "http://localhost:3000"

// Surfaces these as env vars so contributors can point the script at any
// row that's currently popular in their local index. The defaults match
// rows we expect to exist once the HF connector has crawled.
const DATASET_SLUG =
  process.env.MARKETING_DATASET_SLUG ??
  "hf-huggingface-documentation-images"
const MODEL_SLUG =
  process.env.MARKETING_MODEL_SLUG ??
  "hf-meta-llama-llama-4-maverick"
const COMPARE_IDS =
  process.env.MARKETING_COMPARE_IDS ??
  `${MODEL_SLUG},hf-deepseek-ai-deepseek-v3-2`

interface CaptureEntry {
  filename: string
  route: string
  viewport: { width: number; height: number }
  /** CSS selector that has to render before the screenshot fires. */
  waitFor: string
  /** Optional small interaction (e.g. typing in the hero search). */
  interact?: "open-livesearch" | "click-benchmarks-tab"
  /** Capture the full scrollable page instead of just the viewport. */
  fullPage?: boolean
}

const MANIFEST: CaptureEntry[] = [
  {
    filename: "hero-graph.png",
    route: `/datasets/${encodeURIComponent(DATASET_SLUG)}`,
    viewport: { width: 1440, height: 900 },
    waitFor: "main",
  },
  {
    filename: "search-results.png",
    route: "/search?q=medical+imaging",
    viewport: { width: 1440, height: 900 },
    waitFor: "main",
  },
  {
    // The marketing home no longer carries a primary search input — the
    // type-ahead lives in the product TopBar. Capture from /explore so the
    // dropdown widget is visible against a real surface.
    filename: "live-search.png",
    route: "/explore",
    viewport: { width: 1440, height: 900 },
    waitFor: "[data-primary-search]",
    interact: "open-livesearch",
  },
  {
    filename: "dataset-detail.png",
    route: `/datasets/${encodeURIComponent(DATASET_SLUG)}`,
    viewport: { width: 1440, height: 900 },
    waitFor: "h1",
  },
  {
    filename: "model-detail.png",
    route: `/models/${encodeURIComponent(MODEL_SLUG)}`,
    viewport: { width: 1440, height: 900 },
    waitFor: "h1",
  },
  {
    filename: "model-benchmarks.png",
    route: `/models/${encodeURIComponent(MODEL_SLUG)}`,
    viewport: { width: 1440, height: 900 },
    waitFor: "h1",
    interact: "click-benchmarks-tab",
  },
  {
    filename: "model-leaderboard.png",
    route: "/models/leaderboard/mmlu-pro",
    viewport: { width: 1440, height: 900 },
    waitFor: "h1",
  },
  {
    filename: "explore-dashboard.png",
    route: "/explore",
    viewport: { width: 1440, height: 900 },
    waitFor: "h1",
  },
  {
    filename: "model-comparison.png",
    route: `/models/compare?ids=${encodeURIComponent(COMPARE_IDS)}`,
    viewport: { width: 1440, height: 900 },
    waitFor: "h1",
  },
  {
    filename: "search-results-mobile.png",
    route: "/search?q=medical+imaging",
    viewport: { width: 390, height: 844 },
    waitFor: "main",
  },
  {
    filename: "dataset-detail-mobile.png",
    route: `/datasets/${encodeURIComponent(DATASET_SLUG)}`,
    viewport: { width: 390, height: 844 },
    waitFor: "h1",
  },
]

async function capture() {
  await mkdir(OUT_DIR, { recursive: true })
  const browser = await chromium.launch({ headless: true })
  try {
    for (const entry of MANIFEST) {
      const ctx = await browser.newContext({
        viewport: entry.viewport,
        deviceScaleFactor: 2,
        colorScheme: "dark",
      })
      const page = await ctx.newPage()
      const url = `${SITE_URL}${entry.route}`
      process.stdout.write(`→ ${entry.filename}  ${url}\n`)
      try {
        await page.goto(url, { waitUntil: "networkidle", timeout: 60_000 })
        await page.waitForSelector(entry.waitFor, { timeout: 30_000 })
        if (entry.interact === "open-livesearch") {
          // Focus the typeahead and seed a query so the dropdown opens.
          await page.fill("[data-primary-search]", "imagenet")
          // Wait for the debounce + fetch to settle.
          await page.waitForTimeout(500)
        } else if (entry.interact === "click-benchmarks-tab") {
          // ModelDetailClient renders tabs client-side via useState; the
          // URL doesn't drive them, so click the tab button to switch.
          await page.getByRole("tab", { name: /benchmarks/i }).click()
          // Tab swap is AnimatePresence-driven — wait for the new body to
          // mount before screenshotting.
          await page.waitForTimeout(500)
        }
        // Small settle for animations + lazy chunks.
        await page.waitForTimeout(400)
        await page.screenshot({
          path: join(OUT_DIR, entry.filename),
          fullPage: entry.fullPage ?? false,
        })
      } catch (err) {
        process.stderr.write(
          `  ! failed: ${(err as Error).message.split("\n")[0]}\n`
        )
      } finally {
        await ctx.close()
      }
    }
  } finally {
    await browser.close()
  }
  process.stdout.write(`\nDone. PNGs written to ${OUT_DIR}\n`)
}

capture().catch((err) => {
  process.stderr.write(`${(err as Error).message}\n`)
  process.exit(1)
})
