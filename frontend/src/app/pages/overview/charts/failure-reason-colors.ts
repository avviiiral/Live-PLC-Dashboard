/** Stable reason-to-color mapping shared by both failure visualizations. */
const FAILURE_REASON_PALETTE = [
  '#c65d45', '#d78b35', '#8b6fbd', '#3e8f88', '#5278a8',
  '#ad784e', '#78964b', '#b45f86', '#87919b', '#5f8fbd',
];

export function failureReasonColor(code: string): string {
  const normalized = code.trim().toLowerCase().replace(/[^a-z0-9]+/g, '_');
  let hash = 2166136261;
  for (let index = 0; index < normalized.length; index++) {
    hash ^= normalized.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  return FAILURE_REASON_PALETTE[(hash >>> 0) % FAILURE_REASON_PALETTE.length];
}
