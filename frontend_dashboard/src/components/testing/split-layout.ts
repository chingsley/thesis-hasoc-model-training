import { cn } from '@/lib/utils';

/**
 * Split layout shared by the two Classify Posts tabs (Single Text and Batch Scanner), so both open
 * the same way and move with the same timing. The input pane starts centred; the first run splits
 * the tab into input | result, and it stays split for later runs.
 */

/**
 * Timing shared by the split animation, so the input pane and the result pane move together.
 * Kept as one literal so Tailwind sees every class.
 */
export const SPLIT_MOTION = 'duration-500 ease-[cubic-bezier(0.22,1,0.36,1)] motion-reduce:transition-none';

/**
 * Two tracks from the start: the result track is 0fr until the first run, then both become 1fr,
 * and the browser animates grid-template-columns between them. Below the xl breakpoint the panes
 * stack instead, as the two cards of the Explainability page do. The caller's wrapper must be the
 * `@container` (the result pane's width is measured against it).
 */
export function splitGridClass(split: boolean): string {
  return cn(
    'grid grid-cols-1 items-start gap-y-5 [--split-gap:1.5rem]',
    'transition-[grid-template-columns,column-gap]',
    SPLIT_MOTION,
    split
      ? 'xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] xl:gap-x-(--split-gap)'
      : 'xl:grid-cols-[minmax(0,1fr)_minmax(0,0fr)] xl:gap-x-0',
  );
}

/** The input pane: centred at a reading width before the split, the full left track after it. */
export function splitInputPaneClass(split: boolean): string {
  return cn(
    'mx-auto w-full min-w-0 space-y-5 transition-[max-width]',
    SPLIT_MOTION,
    split ? 'max-w-full' : 'max-w-3xl',
  );
}

/**
 * Inner box of the result pane. Pinned to the final half width (100cqw is the container's width),
 * so the content does not reflow while its track grows; it slides in from the right instead.
 */
export const SPLIT_RESULT_PANE =
  'w-full animate-in fade-in duration-500 xl:w-[calc((100cqw_-_var(--split-gap))_/_2)]';
