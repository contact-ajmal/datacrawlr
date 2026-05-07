const PALETTES: [string, string][] = [
  ["#5EEAD4", "#A78BFA"],
  ["#A78BFA", "#F472B6"],
  ["#FBBF24", "#F472B6"],
  ["#5EEAD4", "#BEF264"],
  ["#BEF264", "#FBBF24"],
  ["#F472B6", "#5EEAD4"],
]

function hash(s: string): number {
  let h = 0
  for (const c of s) h = (h * 31 + c.charCodeAt(0)) >>> 0
  return h
}

export function gradientForId(id: string): string {
  const h = hash(id)
  const angle = (h * 7) % 360
  const [a, b] = PALETTES[h % PALETTES.length]
  return `linear-gradient(${angle}deg, ${a} 0%, #07080A 50%, ${b} 100%)`
}

export function softGradientForId(id: string): string {
  const h = hash(id)
  const [a, b] = PALETTES[h % PALETTES.length]
  return `linear-gradient(135deg, ${a}33 0%, ${b}33 100%)`
}
