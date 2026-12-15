/** Stable per-test failure colors shared by both failure visualizations. */
const EXPLICIT_FAILURE_REASON_COLORS: Record<string, string> = {
  aging_test_mw410: '#e53935',       // Red
  coil_resistance_mw426: '#2563eb',  // Blue
};

function normalizeReasonCode(code: string): string {
  return code.trim().toLowerCase().replace(/[^a-z0-9]+/g, '_');
}

/**
 * Explicitly named test tags keep their requested colors. Other test tags get
 * a deterministic hue derived from their code, so different reasons do not
 * cycle through a small palette and accidentally share the same color.
 */
export function failureReasonColor(code: string): string {
  const normalized = normalizeReasonCode(code);
  const explicit = EXPLICIT_FAILURE_REASON_COLORS[normalized];
  if (explicit) return explicit;

  let hash = 2166136261;
  for (let index = 0; index < normalized.length; index++) {
    hash ^= normalized.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  const hue = (hash >>> 0) % 360;
  return `hsl(${hue} 62% 46%)`;
}
