"use client"

import { motion, type Variants } from "framer-motion"
import type { ReactNode } from "react"

const fadeUp: Variants = {
  hidden: { opacity: 0, y: 16 },
  visible: {
    opacity: 1,
    y: 0,
    transition: { duration: 0.5, ease: "easeOut" },
  },
}

interface SectionFadeProps {
  children: ReactNode
  className?: string
  amount?: number
}

export function SectionFade({ children, className, amount = 0.2 }: SectionFadeProps) {
  return (
    <motion.div
      initial="hidden"
      whileInView="visible"
      viewport={{ once: true, amount }}
      variants={fadeUp}
      className={className}
    >
      {children}
    </motion.div>
  )
}
