import type { VegType } from "../types";

const VEG_WORDS = { veg: "Vegetarian", egg: "Contains egg", nonveg: "Not vegetarian" };

/** The mark printed on every food packet in India: a dot for vegetarian, a triangle for meat. */
export function VegMark({ type }: { type: VegType }) {
  return (
    <svg className={`veg-mark ${type}`} viewBox="0 0 16 16" role="img" aria-label={VEG_WORDS[type]}>
      <title>{VEG_WORDS[type]}</title>
      <rect x="1" y="1" width="14" height="14" rx="1.5" fill="#fff" stroke="currentColor" strokeWidth="1.8" />
      {type === "nonveg" ? <path d="M8 4l4 7.4H4z" fill="currentColor" /> : <circle cx="8" cy="8" r="3.7" fill="currentColor" />}
    </svg>
  );
}

/** One chilli per spice level. */
export function Spice({ level }: { level: number }) {
  if (level === 0) return <span className="spice-none">Not spicy</span>;
  return (
    <span className="spice" role="img" aria-label={`Spice ${level} of 5`} title={`Spice ${level} of 5`}>
      {Array.from({ length: level }, (_, i) => (
        <svg key={i} viewBox="0 0 12 16" aria-hidden="true">
          <path d="M7.2 3.6c2.6 1 3.2 4 1.6 7-1.4 2.700-4 4.400-6.800 4.700 2-1.500 2.700-3 2.900-5.300.2-2.300-.2-4.400 2.300-6.400z" fill="#c22f1d" />
          <path d="M6.900 4.200C6.600 2.500 7.400 1.300 8.900.9" fill="none" stroke="#1d7a3c" strokeWidth="1.500" strokeLinecap="round" />
        </svg>
      ))}
    </span>
  );
}
