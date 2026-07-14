export function AgentAtlasField() {
  return (
    <svg
      data-testid="agent-atlas-field"
      aria-hidden="true"
      focusable="false"
      className="mo-agent-atlas-field pointer-events-none"
      viewBox="0 0 1200 620"
      preserveAspectRatio="xMidYMid slice"
    >
      <defs>
        <linearGradient id="atlas-wash" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="var(--mo-blue)" stopOpacity=".11" />
          <stop offset=".75" stopColor="var(--mo-electric-cyan)" stopOpacity=".03" />
        </linearGradient>
        <pattern id="atlas-grid" width="96" height="96" patternUnits="userSpaceOnUse">
          <circle cx="4" cy="4" r="1.2" fill="var(--mo-line-strong)" opacity=".34" />
        </pattern>
      </defs>
      <rect width="1200" height="620" fill="url(#atlas-grid)" />
      <path className="mo-atlas-wash" d="M710 40 1160 0l40 290-288 70-160-88Z" fill="url(#atlas-wash)" />
      <g fill="none" stroke="var(--mo-blue)" strokeWidth="1.2" opacity=".5">
        <path className="mo-atlas-line" pathLength="1" d="M80 448C250 340 342 396 470 268S760 84 1080 132" />
        <path className="mo-atlas-line mo-atlas-line--delay" pathLength="1" d="M120 520 360 254l235 220 330-336 190 220" />
        <path className="mo-atlas-line mo-atlas-line--late" pathLength="1" d="M600 36v540M930 38v498M32 300h1128" opacity=".24" />
      </g>
      <g fill="var(--mo-paper-strong)" stroke="var(--mo-blue)" strokeWidth="1.4">
        <circle cx="360" cy="254" r="14" /><circle cx="360" cy="254" r="4" fill="var(--mo-blue)" />
        <circle cx="595" cy="474" r="22" /><circle cx="595" cy="474" r="5" fill="var(--mo-blue)" />
        <circle cx="925" cy="138" r="17" /><circle cx="925" cy="138" r="4" fill="var(--mo-blue)" />
      </g>
      <g fill="var(--mo-blue)" fontFamily="ui-monospace, monospace" fontSize="12" letterSpacing="3" opacity=".7">
        <text x="380" y="244">NODE 01</text><text x="620" y="500">EVIDENCE / 03</text><text x="948" y="126">TRACE</text>
      </g>
      <text x="918" y="560" fill="var(--mo-blue)" fontFamily="serif" fontSize="190" opacity=".06">R</text>
    </svg>
  )
}
