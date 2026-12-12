/**
 * The OpenLaw mark: a section sign (§) on a saffron tile. It names the thing
 * the product is about -- the section of law an answer cites -- and reads at
 * favicon size. Night ink on saffron is 9.3:1.
 */
export default function LandingMark({ size = 32 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <rect width="32" height="32" rx="8" fill="#f2a93b" />
      <text
        x="16"
        y="23"
        textAnchor="middle"
        fontSize="22"
        fontWeight="700"
        fontFamily="Georgia, 'Times New Roman', serif"
        fill="#14130f"
      >
        §
      </text>
    </svg>
  )
}
