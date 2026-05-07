import type { Metadata } from "next"
import { Geist, Geist_Mono } from "next/font/google"
import { MotionConfig } from "framer-motion"
import { Toaster } from "sonner"

import { GlobalShortcuts } from "@/components/layout/GlobalShortcuts"
import { TopBar } from "@/components/layout/TopBar"
import { ThemeProvider } from "@/components/theme-provider"
import { TooltipProvider } from "@/components/ui/tooltip"
import "./globals.css"

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
})

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
})

export const metadata: Metadata = {
  title: "Datacrawlr — The dataset intelligence layer",
  description:
    "Semantic search across HuggingFace, Kaggle, GitHub, and research papers — with AI summaries that tell you what to actually use.",
  icons: {
    icon: "/favicon.svg",
  },
  openGraph: {
    title: "Datacrawlr — The dataset intelligence layer",
    description:
      "Semantic search across HuggingFace, Kaggle, GitHub, and research papers — with AI summaries that tell you what to actually use.",
    type: "website",
    siteName: "Datacrawlr",
    images: [
      {
        url: "/og/default.png",
        width: 1200,
        height: 630,
        alt: "Datacrawlr — The dataset intelligence layer",
      },
    ],
  },
  twitter: {
    card: "summary_large_image",
    title: "Datacrawlr — The dataset intelligence layer",
    description:
      "Semantic search across HuggingFace, Kaggle, GitHub, and research papers — with AI summaries that tell you what to actually use.",
    images: ["/og/default.png"],
  },
}

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode
}>) {
  return (
    <html lang="en" className="dark" suppressHydrationWarning>
      <body
        className={`${geistSans.variable} ${geistMono.variable} bg-base text-primary font-sans antialiased selection:bg-accent/20 selection:text-primary`}
      >
        <ThemeProvider attribute="class" defaultTheme="dark" enableSystem={false}>
          <MotionConfig reducedMotion="user">
            <TooltipProvider delayDuration={200}>
              <TopBar />
              {children}
              <GlobalShortcuts />
              <Toaster
                theme="dark"
                position="bottom-right"
                toastOptions={{
                  classNames: {
                    toast:
                      "!bg-[var(--bg-overlay)] !border !border-[var(--border-subtle)] !text-[var(--text-primary)] !rounded-md",
                    description: "!text-[var(--text-secondary)]",
                  },
                }}
              />
            </TooltipProvider>
          </MotionConfig>
        </ThemeProvider>
      </body>
    </html>
  )
}
