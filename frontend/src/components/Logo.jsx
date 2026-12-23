/**
 * Minimal, pure-SVG geometric brand mark for RepoMind AI.
 * Represents connected code nodes in a restrained monochrome + blue accent palette.
 */
export default function Logo({ className = 'h-6 w-6' }) {
  return (
    <svg
      viewBox="0 0 28 28"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-hidden="true"
    >
      <rect x="1.5" y="1.5" width="25" height="25" rx="6" stroke="#111110" strokeWidth="1.5" />
      <line x1="9" y1="9" x2="19" y2="10.5" stroke="#111110" strokeWidth="1.25" strokeOpacity="0.45" />
      <line x1="9" y1="9" x2="11" y2="19" stroke="#111110" strokeWidth="1.25" strokeOpacity="0.45" />
      <line x1="19" y1="10.5" x2="11" y2="19" stroke="#2563EB" strokeWidth="1.35" strokeOpacity="0.85" />
      <line x1="19" y1="10.5" x2="19.5" y2="19" stroke="#111110" strokeWidth="1.25" strokeOpacity="0.45" />
      <circle cx="9" cy="9" r="2.25" fill="#111110" />
      <circle cx="19" cy="10.5" r="2.5" fill="#2563EB" />
      <circle cx="11" cy="19" r="2.1" fill="#111110" />
      <circle cx="19.5" cy="19" r="1.75" fill="#57534E" />
    </svg>
  )
}
