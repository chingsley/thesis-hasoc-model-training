import { useMemo, useRef, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Download, FileText, Loader2, Upload } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { HateProbCell, PostIdCell, PredictionCell } from '@/components/dashboard/post-cells';
import { useDashboardStore } from '@/lib/store/dashboard';
import { batchClassify } from '@/lib/api/client';
import { parseBatchUploadFile } from '@/lib/batch-csv';
import type { BatchResult, Language } from '@/lib/types';
import { cn } from '@/lib/utils';
import { SPLIT_RESULT_PANE, splitGridClass, splitInputPaneClass } from './split-layout';

const languageName = (value: Language) => (value === 'igbo' ? 'Igbo' : 'Yoruba');

/** One upload: the validated messages, the language they are classified in, and the file name. */
type BatchRun = { texts: string[]; language: Language; fileName: string; };

function downloadResults(results: BatchResult[], language: Language) {
  const header = 'id,tweet,predicted_label,normal_prob,abuse_prob,hate_prob';
  const rows = results.map(
    (r) =>
      `${r.id},"${r.tweet.replace(/"/g, '""')}",${r.predicted_label},${r.probabilities.normal.toFixed(3)},${r.probabilities.abuse.toFixed(3)},${r.probabilities.hate.toFixed(3)}`,
  );
  const csv = [header, ...rows].join('\n');
  // The UTF-8 byte-order mark lets Excel show Igbo and Yoruba letters (ị, ọ, ẹ, ṣ, tone marks) correctly.
  const blob = new Blob(['\uFEFF' + csv], { type: 'text/csv;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `batch_results_${language}_${new Date().toISOString().split('T')[0]}.csv`;
  a.click();
  URL.revokeObjectURL(url);
}

export function BatchScanner() {
  const language = useDashboardStore((s) => s.language);
  const languageLabel = languageName(language);
  const [dragging, setDragging] = useState(false);
  const [rejected, setRejected] = useState<{ fileName: string; errors: string[]; } | null>(null);
  // As in Single Text: the tab opens with the upload card centred; the first accepted file splits
  // it into upload | results, and it stays split, so another file can be chosen on the left.
  const [split, setSplit] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const queryClient = useQueryClient();

  const mutation = useMutation({
    // The language is part of the request, so a later switch in the header does not change which
    // model the shown results belong to.
    mutationFn: (run: BatchRun) => batchClassify(run.texts, run.language),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['overview-stats'] });
      queryClient.invalidateQueries({ queryKey: ['volume'] });
    },
  });

  const results = mutation.data;
  const submitted = mutation.variables;

  const counts = useMemo(() => {
    if (!results) return null;
    return {
      total: results.length,
      normal: results.filter((r) => r.predicted_label === 'Normal').length,
      abuse: results.filter((r) => r.predicted_label === 'Abuse').length,
      hate: results.filter((r) => r.predicted_label === 'Hate').length,
    };
  }, [results]);

  const parseAndRun = (file: File) => {
    if (mutation.isPending) return;
    // A new file replaces the shown results, as New document does in Single Text. If the file is
    // rejected, the result pane goes back to its empty state rather than keeping older results.
    mutation.reset();
    setRejected(null);
    const reader = new FileReader();
    reader.onload = (ev) => {
      const parsed = parseBatchUploadFile(ev.target?.result as string);
      if (!parsed.ok) {
        setRejected({ fileName: file.name, errors: parsed.errors });
        toast.error('CSV validation failed', { description: parsed.errors[0] });
        return;
      }
      setSplit(true);
      mutation.mutate({ texts: parsed.texts, language, fileName: file.name });
    };
    reader.readAsText(file);
  };

  const handleFileUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) parseAndRun(file);
    e.target.value = '';
  };

  const resultHint = 'Choose a file to see the label and the probability of Hate for every message in it.';

  return (
    <div className="@container animate-in fade-in duration-300">
      {/* The result track opens on the first accepted file (split-layout.ts, shared with Single Text). */}
      <div className={splitGridClass(split)}>
        <div className={splitInputPaneClass(split)}>
          <div className="overflow-hidden rounded-[4px] border border-[var(--hg-border)]">
            <div className="border-b border-[var(--hg-border)] bg-[var(--hg-canvas)]/50 px-4 py-2.5">
              <div className="flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <p className="text-sm font-semibold text-[var(--hg-ink)]">
                    {split ? 'Classify another file' : 'File to classify'}
                  </p>
                  <p className="text-[11px] text-[var(--hg-muted)]">
                    One message per line, or a CSV with a header row and a{' '}
                    <span className="font-medium">text</span> /{' '}
                    <span className="font-medium">tweet</span> column. Not dashboard exports. Real{' '}
                    {languageLabel} sentences only.
                  </p>
                </div>
                <span className="shrink-0 rounded-[4px] bg-white px-1.5 py-0.5 text-[10px] font-medium tracking-wide text-[var(--hg-brand)] uppercase ring-1 ring-[var(--hg-border)]">
                  {languageLabel}
                </span>
              </div>
            </div>

            <div className="bg-white p-3">
              <div
                className={cn(
                  'flex min-h-[116px] flex-col items-center justify-center gap-2 rounded-[4px] border border-dashed px-4 py-5 text-center transition-colors',
                  dragging
                    ? 'border-[var(--hg-brand)] bg-[var(--hg-soft)]/40'
                    : 'border-[var(--hg-border)] bg-[var(--hg-canvas)]/40',
                )}
                onDragOver={(e) => {
                  e.preventDefault();
                  if (!mutation.isPending) setDragging(true);
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={(e) => {
                  e.preventDefault();
                  setDragging(false);
                  const file = e.dataTransfer.files?.[0];
                  if (file) parseAndRun(file);
                }}
              >
                <div className="flex size-9 items-center justify-center rounded-[4px] bg-white ring-1 ring-[var(--hg-border)]">
                  <Upload className="size-4 text-[var(--hg-brand)]" aria-hidden />
                </div>
                <p className="text-sm font-medium text-[var(--hg-ink)]">
                  Drop a .csv or .txt file here
                </p>
                <p className="text-xs text-[var(--hg-muted)]">
                  or use Choose file below. Every message is classified as {languageLabel}.
                </p>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-3 border-t border-[var(--hg-border)] bg-white px-4 py-3">
              <Button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                disabled={mutation.isPending}
                className="h-8 rounded-[4px] bg-[var(--hg-brand)] px-3 text-white hover:bg-[var(--hg-brand)]/90"
              >
                {mutation.isPending ? (
                  <Loader2 className="size-3.5 animate-spin" aria-hidden />
                ) : (
                  <Upload className="size-3.5" aria-hidden />
                )}
                {mutation.isPending ? 'Classifying…' : split ? 'Choose another file' : 'Choose file'}
              </Button>
              <input
                ref={fileInputRef}
                type="file"
                accept=".csv,.txt"
                onChange={handleFileUpload}
                className="hidden"
              />
              {submitted ? (
                <p className="inline-flex min-w-0 items-center gap-1.5 text-[11px] text-[var(--hg-muted)]">
                  <FileText className="size-3 shrink-0" aria-hidden />
                  <span className="truncate" title={submitted.fileName}>
                    {submitted.fileName}
                  </span>
                  <span className="text-[var(--hg-subtle)]">·</span>
                  <span className="font-mono tabular-nums text-[var(--hg-ink)]">
                    {submitted.texts.length}
                  </span>
                  messages
                </p>
              ) : (
                <p className="text-[11px] text-[var(--hg-muted)]">.csv or .txt</p>
              )}
            </div>
          </div>

          {rejected && (
            <div
              className="rounded-[4px] border border-amber-500/40 bg-amber-500/5 px-4 py-3"
              role="alert"
            >
              <p className="text-sm font-medium text-[var(--hg-ink)]">File not accepted</p>
              <p className="mt-0.5 text-xs text-[var(--hg-muted)]">{rejected.fileName}</p>
              <ul className="mt-2 list-disc space-y-1 pl-4 text-xs text-[var(--hg-muted)]">
                {rejected.errors.map((err) => (
                  <li key={err}>{err}</li>
                ))}
              </ul>
            </div>
          )}

          {split ? null : (
            <p className="text-center text-xs text-[var(--hg-muted)]">{resultHint}</p>
          )}
        </div>

        {split ? (
          <div className="min-w-0">
            <div className={SPLIT_RESULT_PANE}>
              {mutation.isPending ? (
                <div
                  role="status"
                  className="flex animate-in flex-col items-center justify-center gap-1.5 rounded-[4px] border border-dashed border-[var(--hg-border)] px-4 py-12 text-center fade-in duration-300"
                >
                  <Loader2 className="size-5 animate-spin text-[var(--hg-subtle)]" aria-hidden />
                  <p className="text-sm font-medium text-[var(--hg-ink)]">
                    Classifying {submitted?.texts.length ?? ''} messages…
                  </p>
                  <p className="max-w-sm text-xs text-[var(--hg-muted)]">
                    The results will appear here.
                  </p>
                </div>
              ) : mutation.isError ? (
                <div className="animate-in rounded-[4px] border border-[var(--hg-secondary)]/25 bg-[var(--hg-secondary)]/5 px-4 py-3 fade-in duration-300">
                  <p className="text-sm font-medium text-[var(--hg-secondary)]">
                    Batch classification failed
                  </p>
                  <p className="mt-0.5 text-xs text-[var(--hg-muted)]">
                    Check that the backend is running and reachable via the Vite proxy, then try again.
                  </p>
                </div>
              ) : results && counts && submitted ? (
                <div className="animate-in space-y-4 fade-in duration-300">
                  <div className="flex flex-wrap items-start gap-x-6 gap-y-2 border-b border-[var(--hg-border)] pb-3">
                    {[
                      { label: 'Texts', value: counts.total, hint: 'Classified in this run' },
                      { label: 'Normal', value: counts.normal, hint: 'Safe / non-toxic' },
                      { label: 'Abuse', value: counts.abuse, hint: 'Offensive / abusive' },
                      { label: 'Hate', value: counts.hate, hint: 'Hate speech' },
                    ].map((item) => (
                      <div key={item.label} className="min-w-0">
                        <p className="text-[10px] font-medium tracking-wide text-[var(--hg-subtle)] uppercase">
                          {item.label}
                        </p>
                        <p className="text-sm font-semibold tabular-nums text-[var(--hg-ink)]">
                          {item.value}
                        </p>
                        <p className="truncate text-[10px] text-[var(--hg-muted)]">{item.hint}</p>
                      </div>
                    ))}
                  </div>

                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0 flex-1">
                      <h3 className="text-base font-semibold text-[var(--hg-ink)]">Results</h3>
                      <p className="mt-0.5 text-xs text-[var(--hg-muted)]">
                        Each message in {submitted.fileName}, with its label and the probability of
                        Hate. Classified as {languageName(submitted.language)}.
                      </p>
                    </div>
                    <Button
                      type="button"
                      variant="outline"
                      onClick={() => downloadResults(results, submitted.language)}
                      className="h-8 shrink-0 rounded-[4px] border-[var(--hg-border)]"
                    >
                      <Download className="size-3.5" aria-hidden />
                      Download results
                    </Button>
                  </div>

                  <ul className="max-h-[560px] space-y-1.5 overflow-auto">
                    {results.map((r) => (
                      <li
                        key={r.id}
                        className="rounded-[4px] border border-[var(--hg-border)] bg-white px-3 py-2.5"
                      >
                        <div className="mb-1.5 flex flex-wrap items-center gap-2">
                          <PredictionCell label={r.predicted_label} />
                          <PostIdCell id={r.id} />
                          <div className="ml-auto">
                            <HateProbCell value={r.probabilities.hate} />
                          </div>
                        </div>
                        <p className="line-clamp-2 text-sm leading-snug text-[var(--hg-ink)]" title={r.tweet}>
                          {r.tweet}
                        </p>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : (
                <div className="flex animate-in flex-col items-center justify-center gap-1.5 rounded-[4px] border border-dashed border-[var(--hg-border)] px-4 py-12 text-center fade-in duration-300">
                  <FileText className="size-5 text-[var(--hg-subtle)]" aria-hidden />
                  <p className="text-sm font-medium text-[var(--hg-ink)]">No results yet</p>
                  <p className="max-w-sm text-xs text-[var(--hg-muted)]">{resultHint}</p>
                </div>
              )}
            </div>
          </div>
        ) : null}
      </div>
    </div>
  );
}
