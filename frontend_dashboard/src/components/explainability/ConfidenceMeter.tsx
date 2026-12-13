import type { ReactNode } from 'react';
import type { ExplanationPayload } from '@/lib/types';
import { Info } from 'lucide-react';
import { Popover } from '@base-ui/react/popover';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { INFO_TRIGGER_CLASS, InfoIcon } from '@/components/ui/info-tip';
import { cn } from '@/lib/utils';
import { ExplanationStatusBadge } from '@/components/explainability/ExplanationStatusBadge';
import {
  AGREEMENT_TARGET,
  FIDELITY_TARGET,
  STABILITY_TARGET,
  explanationStatus,
} from '@/lib/explanation-status';

interface ConfidenceMeterProps {
  /** Partial metrics are fine — missing values render as loading or unavailable. */
  metrics: ExplanationPayload['metrics'];
  /** True while any explanation method request that can fill these tiles is still in flight. */
  loading?: boolean;
  /** Plain view: one sentence per value in place of the three tiles. */
  summary?: boolean;
}

/** Plain language is the default view, for moderators without an ML background. */
const HELP_VIEWS = [
  { value: 'plain', label: 'Plain language' },
  { value: 'technical', label: 'Technical' },
] as const;

type HelpView = (typeof HELP_VIEWS)[number]['value'];

const METRIC_HELP = [
  {
    label: 'Cross-Method Agreement',
    technical: 'Mean pairwise Jaccard overlap of each method’s top tokens. Higher means LIME, SHAP, attention, and integrated gradients agree on the salient words.',
    plain: 'How closely the four methods (LIME, SHAP, Attention Rollout, Integrated Gradients) highlight the same top words. Higher means they agree on which words determined the classification.',
    computes: 'each method’s 5 strongest words; the overlap between every pair of methods, averaged.',
    threshold: '≥ 50%',
  },
  {
    label: 'LIME Fidelity (AOPC)',
    technical: 'How much predicted-class probability drops when the top attributed tokens are removed. Higher means the explanation points at tokens the model actually relies on.',
    plain: 'How much HateGuard’s certainty in its label drops when LIME’s top highlighted words are removed. Higher means those words strongly influenced the classification.',
    computes: 'the drop in the probability of the predicted label after removing LIME’s strongest words (the top fifth, at least one word) from the post.',
    threshold: '≥ 0.40',
  },
  {
    label: 'LIME Stability (Jaccard)',
    technical: 'Overlap of LIME’s top tokens across two runs on the same text. Higher means the explanation is less noisy and more repeatable.',
    plain: 'How closely LIME highlights the same top words when run twice on the same post. Higher means its highlighting is more consistent.',
    computes: 'LIME runs twice on the same post; the overlap of the 10 strongest words from the two runs.',
    threshold: '≥ 70%',
  },
] as const;

type MetricItem = {
  label: string;
  shortLabel: string;
  value: number | undefined;
  format: (v: number) => string;
  /** Absolute scale used for the bar (value mapped 0→1 against this). */
  scaleMax: number;
  threshold: number;
  /** Threshold position on the absolute scale, 0–1. */
  thresholdRatio: number;
};

type SummaryLine = {
  key: string;
  label: string;
  value: number | undefined;
  target: number;
  sentence: (value: number, good: boolean) => string;
};

const METRIC_HELP_BY_SUMMARY_KEY: Record<string, (typeof METRIC_HELP)[number]> = {
  agreement: METRIC_HELP[0],
  fidelity: METRIC_HELP[1],
  stability: METRIC_HELP[2],
};

const METRIC_HELP_POPUP_CLASS = cn(
  'max-h-[calc(100dvh-10px)] w-[340px] origin-(--transform-origin) overflow-y-auto rounded-[4px] border border-[var(--hg-border)] bg-white p-4 shadow-[var(--hg-shadow)] outline-none',
  'data-open:animate-in data-open:fade-in-0 data-open:zoom-in-95',
  'data-closed:animate-out data-closed:fade-out-0 data-closed:zoom-out-95',
);

function MetricHelpBody({
  metric,
  view,
}: {
  metric: (typeof METRIC_HELP)[number];
  view: HelpView;
}) {
  if (view === 'plain') {
    return <p className="text-xs leading-relaxed text-[var(--hg-muted)]">{metric.plain}</p>;
  }
  return (
    <>
      <p className="text-xs leading-relaxed text-[var(--hg-muted)]">{metric.technical}</p>
      <p className="mt-1 text-[11px] leading-relaxed text-[var(--hg-subtle)]">
        <span className="font-medium">What the code computes:</span> {metric.computes}
      </p>
    </>
  );
}

function MetricHelpPopover({
  summaryKey,
  termLabel,
  status,
}: {
  summaryKey: string;
  termLabel: string;
  /** Plain summary row: icon color matches the former status dot. */
  status?: 'good' | 'below';
}) {
  const metric = METRIC_HELP_BY_SUMMARY_KEY[summaryKey];
  if (!metric) return null;

  const statusHint =
    status === 'good' ? 'Above target. ' : status === 'below' ? 'Below target. ' : '';

  return (
    <Popover.Root>
      <Popover.Trigger
        type="button"
        openOnHover
        delay={150}
        closeDelay={100}
        aria-label={`${statusHint}About ${termLabel}`}
        className={cn(
          INFO_TRIGGER_CLASS,
          status === 'good' &&
            'text-emerald-500 hover:text-emerald-600 data-popup-open:text-emerald-600',
          status === 'below' &&
            'text-amber-500 hover:text-amber-600 data-popup-open:text-amber-600',
        )}
      >
        <InfoIcon />
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Positioner
          side="bottom"
          align="start"
          sideOffset={8}
          collisionAvoidance={{ side: 'shift', fallbackAxisSide: 'none' }}
          className="z-50"
        >
          <Popover.Popup className={METRIC_HELP_POPUP_CLASS}>
            <div className="flex items-start justify-between gap-2">
              <div className="flex min-w-0 items-start gap-2">
                <Info className="mt-0.5 size-3.5 shrink-0 text-[var(--hg-brand)]" aria-hidden />
                <p className="text-sm font-semibold text-[var(--hg-ink)]">{metric.label}</p>
              </div>
              <span className="shrink-0 text-[10px] font-medium text-[var(--hg-subtle)]">
                Target {metric.threshold}
              </span>
            </div>
            <Tabs defaultValue="plain" className="mt-3 gap-3">
              <div className="flex border-b border-[var(--hg-border)]">
                <TabsList
                  aria-label={`${termLabel} wording`}
                  className="h-auto w-fit gap-0 rounded-[4px] rounded-b-none border border-b-0 border-[var(--hg-border)] bg-[var(--hg-canvas)] p-0.5"
                >
                  {HELP_VIEWS.map((view) => (
                    <TabsTrigger
                      key={view.value}
                      value={view.value}
                      className="h-auto flex-none rounded-[4px] px-2 py-1 text-[11px] font-medium text-[var(--hg-muted)] shadow-none transition-colors hover:bg-[var(--hg-soft)] hover:text-black data-active:bg-white data-active:text-[var(--hg-ink)] data-active:shadow-sm"
                    >
                      {view.label}
                    </TabsTrigger>
                  ))}
                </TabsList>
              </div>
              {HELP_VIEWS.map((view) => (
                <TabsContent key={view.value} value={view.value} className="mt-3">
                  <MetricHelpBody metric={metric} view={view.value} />
                </TabsContent>
              ))}
            </Tabs>
          </Popover.Popup>
        </Popover.Positioner>
      </Popover.Portal>
    </Popover.Root>
  );
}

/** Icon column + text block so wrapped lines align with the label, not under the icon. */
function SummaryMetricRow({
  line,
  good,
  className,
  children,
}: {
  line: SummaryLine;
  good?: boolean;
  className?: string;
  children: ReactNode;
}) {
  const status = good === undefined ? undefined : good ? 'good' : 'below';
  return (
    <div className="flex items-start gap-2">
      <MetricHelpPopover summaryKey={line.key} termLabel={line.label} status={status} />
      <p className={cn('min-w-0 flex-1 text-sm leading-relaxed', className)}>
        <span className="font-semibold text-[var(--hg-ink)]">{line.label}:</span> {children}
      </p>
    </div>
  );
}

function MetricTile({ item, loading }: { item: MetricItem; loading: boolean; }) {
  if (item.value === undefined) {
    if (loading) {
      return (
        <div className="animate-pulse space-y-3 px-4 py-3 sm:px-5">
          <div className="h-3 w-24 rounded bg-[var(--hg-border)]" />
          <div className="h-7 w-16 rounded bg-[var(--hg-border)]" />
          <div className="h-1.5 w-full rounded-full bg-[var(--hg-border)]" />
        </div>
      );
    }
    return (
      <div className="space-y-2 px-4 py-3 sm:px-5">
        <p className="text-[11px] font-medium tracking-wide text-[var(--hg-muted)] uppercase">
          {item.shortLabel}
        </p>
        <p className="text-sm font-medium text-[var(--hg-subtle)]">Unavailable</p>
      </div>
    );
  }

  const isGood = item.value >= item.threshold;
  const fill = Math.min(1, Math.max(0, item.value / item.scaleMax));

  return (
    <div className="space-y-3 px-4 py-3 sm:px-5">
      <div className="flex items-center justify-between gap-2">
        <p className="text-[11px] font-medium tracking-wide text-[var(--hg-muted)] uppercase">
          {item.shortLabel}
        </p>
        <span
          className={cn(
            'size-1.5 shrink-0 rounded-full',
            isGood ? 'bg-emerald-500' : 'bg-amber-500',
          )}
          aria-label={isGood ? 'Above target' : 'Below target'}
        />
      </div>
      <p
        className={cn(
          'text-[22px] leading-none font-semibold tracking-tight tabular-nums',
          isGood ? 'text-[var(--hg-ink)]' : 'text-amber-700',
        )}
      >
        {item.format(item.value)}
      </p>
      <div className="relative h-1 overflow-hidden rounded-full bg-white">
        <div
          className={cn(
            'absolute inset-y-0 left-0 rounded-full transition-all duration-500',
            isGood ? 'bg-emerald-500' : 'bg-amber-500',
          )}
          style={{ width: `${fill * 100}%` }}
        />
        <span
          aria-hidden
          className="absolute top-1/2 h-2.5 w-px -translate-y-1/2 bg-[var(--hg-ink)]/25"
          style={{ left: `${item.thresholdRatio * 100}%` }}
          title={`Target ${item.format(item.threshold)}`}
        />
      </div>
    </div>
  );
}

const pct = (v: number) => `${Math.round(v * 100)}%`;

/** The plain-view summary: what each value says about this explanation, in one sentence. */
function MetricSummary({ metrics, loading }: { metrics: ExplanationPayload['metrics']; loading: boolean; }) {
  const lines: SummaryLine[] = [
    {
      key: 'agreement',
      label: 'Methods Agreement',
      value: metrics.cross_method_agreement_mean,
      target: AGREEMENT_TARGET,
      sentence: (v) =>
        `The 4 methods agree ${pct(v)} on which words led to the label (target: at least ${pct(AGREEMENT_TARGET)}).`,
    },
    {
      key: 'fidelity',
      label: 'Fidelity',
      value: metrics.lime_faithfulness_aopc_proxy,
      target: FIDELITY_TARGET,
      sentence: (v, good) =>
        `Removing the words chosen by Method 1 (LIME) ${good ? '' : 'only '}lowered HateGuard’s confidence in the label by ${v.toFixed(3)} (target: at least ${FIDELITY_TARGET.toFixed(2)}).`,
    },
    {
      key: 'stability',
      label: 'Stability',
      value: metrics.lime_stability_jaccard,
      target: STABILITY_TARGET,
      sentence: (v) =>
        v >= 1
          ? `Method 1 (LIME) chose the same top words both times it was run: ${pct(v)} stability (target: at least ${pct(STABILITY_TARGET)}).`
          : `Method 1 (LIME) was run twice, and its top words were ${pct(v)} the same (target: at least ${pct(STABILITY_TARGET)}).`,
    },
  ];

  return (
    <ul className="rounded-[4px] border border-[var(--hg-border)]">
      {lines.map((line) => {
        if (line.value === undefined) {
          return (
            <li key={line.key} className="px-4 py-1.5">
              {loading ? (
                <span className="block h-4 w-3/4 animate-pulse rounded bg-[var(--hg-canvas)]" aria-label={`${line.label} loading`} />
              ) : (
                <SummaryMetricRow line={line} className="text-[var(--hg-muted)]">
                  unavailable.
                </SummaryMetricRow>
              )}
            </li>
          );
        }
        const good = line.value >= line.target;
        return (
          <li key={line.key} className="px-4 py-1.5">
            <SummaryMetricRow line={line} good={good} className="text-[var(--hg-ink)]">
              {line.sentence(line.value, good)}
            </SummaryMetricRow>
          </li>
        );
      })}
    </ul>
  );
}

export function ConfidenceMeter({ metrics, loading = false, summary = false }: ConfidenceMeterProps) {
  const items: MetricItem[] = [
    {
      label: 'Cross-Method Agreement',
      shortLabel: 'Agreement',
      value: metrics.cross_method_agreement_mean,
      format: (v) => `${Math.round(v * 100)}%`,
      scaleMax: 1,
      threshold: AGREEMENT_TARGET,
      thresholdRatio: AGREEMENT_TARGET,
    },
    {
      label: 'LIME Fidelity (AOPC)',
      shortLabel: 'Fidelity',
      value: metrics.lime_faithfulness_aopc_proxy,
      format: (v) => v.toFixed(3),
      scaleMax: 1,
      threshold: FIDELITY_TARGET,
      thresholdRatio: FIDELITY_TARGET,
    },
    {
      label: 'LIME Stability (Jaccard)',
      shortLabel: 'Stability',
      value: metrics.lime_stability_jaccard,
      format: (v) => `${Math.round(v * 100)}%`,
      scaleMax: 1,
      threshold: STABILITY_TARGET,
      thresholdRatio: STABILITY_TARGET,
    },
  ];

  // Same rule as the plain-language view (lib/explanation-status).
  const status = explanationStatus(metrics);
  const settled = status !== 'pending';
  const headerGood = status === 'passing';

  return (
    <section className="space-y-3">
      <div className="flex flex-wrap items-center gap-2 text-[11px]">
        <h3 className="font-semibold tracking-wide text-[var(--hg-muted)] uppercase">
          Explanation Confidence
        </h3>
        {settled ? (
          <ExplanationStatusBadge passing={headerGood} />
        ) : loading ? (
          <span className="font-medium text-[var(--hg-subtle)]">Computing…</span>
        ) : null}
      </div>

      {summary ? (
        <MetricSummary metrics={metrics} loading={loading} />
      ) : (
        <div className="overflow-hidden rounded-[4px] border border-[var(--hg-border)] bg-[var(--hg-canvas)]">
          <div className="grid grid-cols-1 divide-y divide-[var(--primary)] sm:grid-cols-3 sm:divide-x sm:divide-y-0 sm:divide-[var(--primary)]">
            {items.map((item) => (
              <MetricTile key={item.label} item={item} loading={loading} />
            ))}
          </div>
        </div>
      )}
    </section>
  );
}
