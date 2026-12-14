// 作品封面仅作视觉索引。用作品 ID 固定配色，改名或排序后仍能认出同一本。
const palettes = [
  ['#304372', '#869ed0', '#ffe4a8'],
  ['#254e50', '#86b7a9', '#fff0cb'],
  ['#854c48', '#d99a71', '#ffebbd'],
  ['#51406e', '#b399bd', '#fbe7ce'],
  ['#355441', '#a6b68b', '#ffdf98'],
  ['#295775', '#83b5cb', '#f9dab2'],
]

export function ProjectCover({ id }: { id: string }) {
  let seed = 0
  for (const char of id) seed = (Math.imul(seed, 31) + char.charCodeAt(0)) >>> 0
  const [ink, mist, moon] = palettes[seed % palettes.length]
  const flip = seed & 8

  return (
    <div
      aria-hidden="true"
      className="relative aspect-[3/4] w-[4.5rem] shrink-0 overflow-hidden rounded-l-sm rounded-r-md shadow-md ring-1 ring-black/10"
      style={{ backgroundColor: ink }}
    >
      <svg viewBox="0 0 90 120" fill="none" className="size-full">
        <g transform={flip ? 'translate(90 0) scale(-1 1)' : undefined}>
          <circle cx="58" cy="38" r={10 + (seed % 7)} fill={moon} />
          <path d="M12 38h16m-6 4h18m19 6h22m-10 4h18" stroke={moon} opacity=".55" />
          <path d="M0 59 23 46 49 67 78 51 90 59V120H0Z" fill={mist} opacity=".62" />
          <path d="M0 80 40 55 64 71 90 61V120H0Z" fill={mist} />
          <path d="M0 61Q28 65 60 91L90 78V120H0Z" fill={ink} opacity=".75" />
          <path d="M0 102Q20 87 44 85T90 66V120H0Z" fill={ink} />
          <path d="M0 107Q26 89 51 88T90 73M0 111Q26 93 51 92T90 77" stroke={moon} opacity=".55" />
          <path d="m19 25 4 2 4-3m3-5 3 2 4-3" stroke={moon} strokeLinecap="round" />
        </g>
        <path d="M5 0v120" stroke="black" strokeWidth="6" opacity=".16" />
        <path d="M9 0v120" stroke="white" opacity=".32" />
        <rect x="15" y="7" width="68" height="106" stroke={moon} opacity=".45" />
      </svg>
    </div>
  )
}
