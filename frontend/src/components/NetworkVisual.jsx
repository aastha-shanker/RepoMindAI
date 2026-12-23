import { useMemo } from 'react'

/**
 * Custom abstract dotted particle/network visualization representing code
 * modules, symbols, and dependency edges. Deterministic layout with zero
 * external animation libraries.
 */
function buildNetworkData() {
  const nodes = []
  const edges = []

  // Deterministic pseudo-random helper (Mulberry32)
  let seed = 4207
  const rand = () => {
    seed |= 0
    seed = (seed + 0x6d2b79f5) | 0
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }

  // Primary cluster centers representing repository modules
  const hubs = [
    { x: 310, y: 155, r: 4.4, accent: true, label: 'ingest' },
    { x: 430, y: 210, r: 3.6, accent: false, label: 'parse' },
    { x: 255, y: 265, r: 3.8, accent: false, label: 'symbols' },
    { x: 375, y: 315, r: 4.8, accent: true, label: 'graph' },
    { x: 495, y: 140, r: 3.2, accent: false, label: 'chunks' },
    { x: 485, y: 325, r: 3.6, accent: true, label: 'rag' },
    { x: 185, y: 195, r: 3.2, accent: false, label: 'filter' },
    { x: 345, y: 78, r: 2.8, accent: false, label: 'sha' },
    { x: 195, y: 335, r: 2.8, accent: false, label: 'diff' },
    { x: 545, y: 245, r: 3.0, accent: false, label: 'cite' },
  ]

  hubs.forEach((h, i) => {
    nodes.push({
      id: `hub-${i}`,
      x: h.x,
      y: h.y,
      r: h.r,
      accent: h.accent,
      opacity: h.accent ? 0.92 : 0.72,
      pulse: h.accent,
      delay: `${(i * 0.65).toFixed(2)}s`,
    })
  })

  // Connect hub backbone edges
  const hubEdges = [
    [0, 1],
    [0, 2],
    [0, 6],
    [0, 7],
    [1, 3],
    [1, 4],
    [1, 9],
    [2, 3],
    [2, 6],
    [2, 8],
    [3, 5],
    [4, 9],
    [5, 9],
    [3, 9],
    [7, 4],
  ]

  hubEdges.forEach(([a, b]) => {
    const ha = hubs[a]
    const hb = hubs[b]
    edges.push({
      x1: ha.x,
      y1: ha.y,
      x2: hb.x,
      y2: hb.y,
      accent: ha.accent && hb.accent,
      opacity: ha.accent && hb.accent ? 0.42 : 0.14,
    })
  })

  // Fine dotted field arranged in soft orbital clusters around each hub
  hubs.forEach((hub, hIdx) => {
    const count = 22
    for (let i = 0; i < count; i++) {
      const angle = (i / count) * Math.PI * 2 + rand() * 0.4
      const dist = 16 + rand() * 68
      const x = Math.round((hub.x + Math.cos(angle) * dist) * 10) / 10
      const y = Math.round((hub.y + Math.sin(angle) * dist * 0.88) * 10) / 10
      const isAccent = hub.accent && i % 9 === 0
      const r = isAccent ? 2.1 : 1.0 + rand() * 1.15
      nodes.push({
        id: `p-${hIdx}-${i}`,
        x,
        y,
        r: Math.round(r * 10) / 10,
        accent: isAccent,
        opacity: isAccent ? 0.7 : 0.18 + rand() * 0.34,
        pulse: isAccent,
        delay: `${(rand() * 4.5).toFixed(2)}s`,
      })

      if (i % 5 === 0) {
        edges.push({
          x1: hub.x,
          y1: hub.y,
          x2: x,
          y2: y,
          accent: isAccent,
          opacity: isAccent ? 0.24 : 0.08,
        })
      }
    }
  })

  // Sparse ambient grid dots across the right-hand canvas
  for (let gx = 90; gx <= 610; gx += 36) {
    for (let gy = 40; gy <= 385; gy += 36) {
      const dx = gx - 355
      const dy = gy - 215
      const d = Math.sqrt(dx * dx + dy * dy)
      if (d < 255 && rand() > 0.35) {
        nodes.push({
          id: `g-${gx}-${gy}`,
          x: gx,
          y: gy,
          r: 0.9,
          accent: false,
          opacity: Math.max(0.05, 0.16 - d / 2200),
          pulse: false,
          delay: '0s',
        })
      }
    }
  }

  return { nodes, edges }
}

export default function NetworkVisual({ ariaLabel }) {
  const { nodes, edges } = useMemo(() => buildNetworkData(), [])

  return (
    <div
      className="relative w-full max-w-[640px] select-none animate-float-slow"
      role="img"
      aria-label={ariaLabel}
    >
      <svg
        viewBox="0 0 640 420"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        className="h-auto w-full"
      >
        <g>
          {edges.map((edge, idx) => (
            <line
              key={idx}
              x1={edge.x1}
              y1={edge.y1}
              x2={edge.x2}
              y2={edge.y2}
              stroke={edge.accent ? '#2563EB' : '#111110'}
              strokeOpacity={edge.opacity}
              strokeWidth={edge.accent ? 1.15 : 0.85}
            />
          ))}
        </g>
        <g>
          {nodes.map((node) => (
            <circle
              key={node.id}
              cx={node.x}
              cy={node.y}
              r={node.r}
              fill={node.accent ? '#2563EB' : '#111110'}
              fillOpacity={node.opacity}
              className={node.pulse ? 'animate-node-pulse' : undefined}
              style={node.pulse ? { animationDelay: node.delay } : undefined}
            />
          ))}
        </g>
      </svg>
    </div>
  )
}
