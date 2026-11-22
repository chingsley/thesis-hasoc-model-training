import { useCallback, useState } from 'react';
import { Link } from 'react-router-dom';
import { Sparkles } from 'lucide-react';
import { useModelMetrics } from '@/hooks/use-metrics';
import { StatsCards } from '@/components/dashboard/StatsCards';
import { VolumePanel } from '@/components/charts/VolumePanel';
import { Card, CardContent, CardHeader } from '@/components/ui/card';
import { SectionTitle } from '@/components/ui/data-source-badge';
import { PageHeader } from '@/components/layout/PageHeader';
import {
  SummaryStatCell,
  SummaryStatGrid,
  SummaryStatTile,
} from '@/components/ui/summary-stat-strip';
import { buttonVariants } from '@/components/ui/button';
import { PlainStats } from '@/components/plain/PlainStats';
import { PlainVolume } from '@/components/plain/PlainVolume';
import { outOf100 } from '@/lib/plain-language';
import { useViewMode } from '@/lib/store/view-mode';
import { cn } from '@/lib/utils';
import type { ModelMetrics, VolumeDataPoint } from '@/lib/types';

const METRIC_TILES = [
  {
    key: 'accuracy',
    label: 'Accuracy',
    subtitle: 'Overall',
    plainSubtitle: (m: ModelMetrics) => `Gets about ${outOf100(m.accuracy)} of every 100 posts right`,
    format: (m: { accuracy: number; }) => `${(m.accuracy * 100).toFixed(1)}%`,
    accent: false,
  },
  {
    key: 'macro_f1',
    label: 'Macro F1',
    subtitle: 'Balanced',
    plainSubtitle: (m: ModelMetrics) =>
      `Scores about ${outOf100(m.macro_f1)} of 100 for each label, on average, counting missed posts and wrong labels`,
    format: (m: { macro_f1: number; }) => `${(m.macro_f1 * 100).toFixed(1)}%`,
    accent: false,
  },
  {
    key: 'macro_precision',
    label: 'Macro Precision',
    subtitle: 'Positive class',
    plainSubtitle: (m: ModelMetrics) =>
      `When it gives each label, it is right about ${outOf100(m.macro_precision)} times in 100, on average`,
    format: (m: { macro_precision: number; }) => `${(m.macro_precision * 100).toFixed(1)}%`,
    accent: false,
  },
  {
    key: 'macro_recall',
    label: 'Macro Recall',
    subtitle: 'Coverage',
    plainSubtitle: (m: ModelMetrics) =>
      `Finds about ${outOf100(m.macro_recall)} of every 100 posts for each label, on average`,
    format: (m: { macro_recall: number; }) => `${(m.macro_recall * 100).toFixed(1)}%`,
    accent: false,
  },
] as const;

/**
 * The four test-set scores as stat tiles. The plain view keeps the same tiles and swaps each
 * caption for what the number means in practice.
 */
function MetricTiles({ metrics, plain }: { metrics: ModelMetrics; plain: boolean; }) {
  return (
    <SummaryStatGrid columns={4} bleedPadding={false}>
      {METRIC_TILES.map((tile, index) => (
        <SummaryStatCell key={tile.key} index={index} columns={4}>
          <SummaryStatTile
            label={tile.label}
            value={tile.format(metrics)}
            subtitle={plain ? tile.plainSubtitle(metrics) : tile.subtitle}
            valueClassName={tile.accent ? 'text-[var(--hg-secondary)]' : undefined}
          />
        </SummaryStatCell>
      ))}
    </SummaryStatGrid>
  );
}

function MetricsUnavailable({ plain }: { plain: boolean }) {
  return (
    <div className="mx-5 my-5 rounded-[4px] border border-dashed border-[var(--hg-border)] bg-[var(--hg-canvas)] px-4 py-6 text-sm text-[var(--hg-muted)] md:mx-6">
      {plain ? (
        <>The test results are not available right now. Please try again later.</>
      ) : (
        <>
          Metrics unavailable. The backend reads <code className="text-xs">test_metrics.json</code> from
          the model&apos;s Hugging Face repo — ensure the backend is running and the repo includes it.
        </>
      )}
    </div>
  );
}

export default function Overview() {
  const viewMode = useViewMode();
  const { data: metrics, isError: metricsError } = useModelMetrics();
  const [volume, setVolume] = useState<VolumeDataPoint[] | undefined>();
  const [periodLabel, setPeriodLabel] = useState('24 Hours');
  const handleVolumeChange = useCallback((data: VolumeDataPoint[] | undefined, label: string) => {
    setVolume(data);
    setPeriodLabel(label);
  }, []);

  const heading = (
    <PageHeader
      description="Totals and trends for selected period."
      actions={
        <Link
          to="/testing"
          className={cn(buttonVariants({ variant: 'default' }), 'h-9 rounded-[4px] px-3.5')}
        >
          <Sparkles aria-hidden />
          Classify a post
        </Link>
      }
    >
      Post Overview
    </PageHeader>
  );

  if (viewMode === 'plain') {
    return (
      <div className="space-y-8">
        {heading}

        <PlainStats />

        <PlainVolume />

        <Card className="pt-0">
          <CardHeader className="rounded-t-[4px] border-b-2 border-[var(--hg-soft-selected)] bg-[var(--hg-soft)] pt-(--card-spacing) pb-4">
            <SectionTitle
              size="md"
              description="How far you can rely on its labels."
              technicalName="Model Performance Summary"
            >
              How often is HateGuard right?
            </SectionTitle>
          </CardHeader>
          <CardContent className="px-0 pt-0">
            {metrics && <MetricTiles metrics={metrics} plain />}
            {metricsError && <MetricsUnavailable plain />}
          </CardContent>
        </Card>
      </div>
    );
  }

  return (
    <div className="space-y-8">
      {heading}

      <StatsCards volume={volume} periodLabel={periodLabel} />

      <VolumePanel onVolumeChange={handleVolumeChange} />

      <Card className="pt-0">
        <CardHeader className="rounded-t-[4px] border-b-2 border-[var(--hg-soft-selected)] bg-[var(--hg-soft)] pt-(--card-spacing) pb-4">
          <SectionTitle size="md" description="Held-out test metrics for the active language model.">
            Model Performance Summary
          </SectionTitle>
        </CardHeader>
        <CardContent className="px-0 pt-0">
          {metrics && <MetricTiles metrics={metrics} plain={false} />}
          {metricsError && <MetricsUnavailable plain={false} />}
        </CardContent>
      </Card>
    </div>
  );
}
