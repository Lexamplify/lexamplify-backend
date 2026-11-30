/* LexAmplify brand mark — the navy "amplify" peak + the grey right stroke.
   Recreated as an inline SVG so it stays crisp at every size and in both
   themes. Swap in the exact brand asset if a pixel-perfect file is provided. */
export default function BrandMark({ size = 28, className, style }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 512 512"
      className={className}
      style={style}
      role="img"
      aria-label="Lexamplify"
    >
      {/* Navy peak: apex top, down to bottom-left, across the base. */}
      <polygon points="250,22 18,492 352,492" fill="#071A52" />
      {/* Grey right stroke, parallel to the peak's right edge. */}
      <polygon points="338,150 418,150 500,492 420,492" fill="#8C8C8C" />
    </svg>
  );
}
