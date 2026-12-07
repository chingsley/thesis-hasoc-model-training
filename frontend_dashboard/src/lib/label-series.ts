/**
 * Label series colours for Normal / Abuse / Hate (stat dots, volume charts, plain outcome bars, etc.).
 * Abuse and Hate match the Review & Report prediction badges (`--warning`, `--destructive`).
 */
export const LABEL_SERIES_COLOR = {
  // Normal: '#2f9e6b',
  Normal: '#38ada9',
  Abuse: 'var(--warning)',
  Hate: 'var(--destructive)',
} as const;
