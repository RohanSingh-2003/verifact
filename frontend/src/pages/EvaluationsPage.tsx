import { useCallback, useEffect, useState } from 'react'
import { AlertCircle, CheckCircle2, Download, FileJson, Lock } from 'lucide-react'
import { exportEvaluationJson, getEvaluations } from '../services/api'
import { PageHeader } from '../components/ui/PageHeader'
import { OfflineReviewPanel } from '../components/research/OfflineReviewPanel'
import { EmptyState, ErrorState, LoadingState } from '../components/ui/Status'
import { classNames, formatScore, formatTimestamp } from '../lib/format'
import type { EvaluationSummary } from '../types'

interface ExportFeedback {
  kind: 'success' | 'error'
  evaluationId: string
  message: string
}

function statusBadgeClasses(status: string): string {
  const norm = status.toLowerCase()
  if (norm === 'completed') return 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border-emerald-500/20'
  if (norm === 'running') return 'bg-sky-500/10 text-sky-700 dark:text-sky-300 border-sky-500/20'
  if (norm === 'paused') return 'bg-amber-500/10 text-amber-700 dark:text-amber-300 border-amber-500/20'
  return 'bg-rose-500/10 text-rose-700 dark:text-rose-300 border-rose-500/20'
}

export function EvaluationsPage() {
  const [evaluations, setEvaluations] = useState<EvaluationSummary[]>([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [exportingId, setExportingId] = useState<string | null>(null)
  const [feedback, setFeedback] = useState<ExportFeedback | null>(null)
  const [adjudicatorToken, setAdjudicatorToken] = useState('')
  const [showAuthInput, setShowAuthInput] = useState(false)

  const loadEvaluations = useCallback(() => {
    setLoading(true)
    setLoadError(null)
    return getEvaluations()
      .then((items) => {
        setEvaluations(items)
      })
      .catch((err: unknown) => {
        setLoadError(
          err instanceof Error
            ? err.message
            : 'Unable to load research evaluations. Check that the FastAPI server is running.',
        )
      })
      .finally(() => {
        setLoading(false)
      })
  }, [])

  useEffect(() => {
    let cancelled = false
    getEvaluations()
      .then((items) => {
        if (!cancelled) setEvaluations(items)
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setLoadError(
            err instanceof Error
              ? err.message
              : 'Unable to load research evaluations. Check that the FastAPI server is running.',
          )
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [])

  async function handleExportJson(run: EvaluationSummary) {
    if (exportingId !== null) return
    setExportingId(run.id)
    setFeedback(null)
    try {
      const filename = await exportEvaluationJson(run.id, run.dataset_name, adjudicatorToken)
      setFeedback({
        kind: 'success',
        evaluationId: run.id,
        message: `Downloaded ${filename}.`,
      })
    } catch (err: unknown) {
      const message = err instanceof Error ? err.message : 'Failed to export JSON archive.'
      if (message.toLowerCase().includes('authorization')) {
        setShowAuthInput(true)
      }
      setFeedback({
        kind: 'error',
        evaluationId: run.id,
        message,
      })
    } finally {
      setExportingId(null)
    }
  }

  return (
    <div>
      <PageHeader
        eyebrow="Research Benchmarks"
        title="Research Evaluations"
        description="Inspect benchmark evaluation runs and download complete backend-redacted JSON archives."
        action={
          <button
            type="button"
            onClick={() => setShowAuthInput((prev) => !prev)}
            className="inline-flex items-center gap-1.5 rounded-[var(--radius-sm)] border border-line bg-surface px-3 py-1.5 text-xs font-medium text-ink-secondary transition-colors hover:bg-surface-muted hover:text-ink"
          >
            <Lock className="h-3.5 w-3.5" />
            {showAuthInput ? 'Hide Adjudicator Token' : 'Adjudicator Token'}
          </button>
        }
      />

      {showAuthInput ? (
        <div className="mb-5 rounded-[var(--radius-md)] border border-line bg-surface p-4">
          <label htmlFor="adjudicator-token-input" className="block text-xs font-medium text-ink">
            Adjudicator Bearer Token (optional unless backend reviewer auth is enabled)
          </label>
          <input
            id="adjudicator-token-input"
            type="password"
            autoComplete="off"
            value={adjudicatorToken}
            onChange={(e) => setAdjudicatorToken(e.target.value)}
            placeholder="Paste adjudicator token if required for unblinded archive export"
            className="mt-2 w-full rounded-[var(--radius-sm)] border border-line bg-canvas px-3 py-2 text-sm text-ink placeholder:text-ink-muted focus:border-ink focus:outline-none"
          />
        </div>
      ) : null}

      {feedback ? (
        <div
          role={feedback.kind === 'error' ? 'alert' : 'status'}
          className={classNames(
            'mb-5 flex items-start gap-2.5 rounded-[var(--radius-md)] border px-4 py-3 text-sm',
            feedback.kind === 'success'
              ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-800 dark:text-emerald-200'
              : 'border-rose-500/30 bg-rose-500/10 text-rose-800 dark:text-rose-200',
          )}
        >
          {feedback.kind === 'success' ? (
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
          ) : (
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          )}
          <span>{feedback.message}</span>
        </div>
      ) : null}

      {loading ? <LoadingState label="Loading research evaluations…" /> : null}
      {loadError ? <ErrorState message={loadError} onRetry={() => void loadEvaluations()} /> : null}

      {!loading && !loadError && evaluations.length === 0 ? (
        <EmptyState
          title="No research evaluations yet"
          description="Run a benchmark evaluation from the CLI or API to inspect and export its JSON archive here."
        />
      ) : null}

      {!loading && !loadError && evaluations.length > 0 ? (
        <div className="space-y-3">
          {evaluations.map((run) => {
            const isExporting = exportingId === run.id
            const anyExporting = exportingId !== null
            return (
              <div
                key={run.id}
                className="flex flex-col gap-3 rounded-[var(--radius-md)] border border-line bg-surface p-4 sm:flex-row sm:items-center sm:justify-between"
              >
                <div className="min-w-0 space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="truncate text-sm font-semibold text-ink">
                      {run.name || run.dataset_name}
                    </h2>
                    <span
                      className={classNames(
                        'inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium',
                        statusBadgeClasses(run.status),
                      )}
                    >
                      {run.status}
                    </span>
                    <span className="rounded bg-surface-muted px-1.5 py-0.5 font-mono text-[11px] text-ink-muted">
                      {run.id.slice(0, 8)}
                    </span>
                  </div>
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-ink-secondary">
                    <span>Dataset: {run.dataset_name}</span>
                    <span>Mode: {run.llm_mode}</span>
                    <span>Examples: {run.completed_examples}</span>
                    <span>Threshold: {formatScore(run.threshold, 2)}</span>
                    {run.f1 !== null ? <span>F1: {formatScore(run.f1, 3)}</span> : null}
                    <span>{formatTimestamp(run.created_at)}</span>
                  </div>
                </div>

                <div className="shrink-0">
                  <button
                    type="button"
                    disabled={anyExporting}
                    onClick={() => void handleExportJson(run)}
                    aria-busy={isExporting}
                    className={classNames(
                      'inline-flex items-center gap-2 rounded-[var(--radius-sm)] border border-line px-3 py-2 text-xs font-medium transition-colors',
                      anyExporting
                        ? 'cursor-not-allowed bg-surface-muted text-ink-muted opacity-70'
                        : 'bg-canvas text-ink hover:bg-surface-muted',
                    )}
                  >
                    {isExporting ? (
                      <>
                        <FileJson className="h-3.5 w-3.5 animate-pulse" />
                        Exporting…
                      </>
                    ) : (
                      <>
                        <Download className="h-3.5 w-3.5" />
                        Export JSON Archive
                      </>
                    )}
                  </button>
                </div>
              </div>
            )
          })}
        </div>
      ) : null}

      {!loading && !loadError && evaluations.length > 0 ? (
        <OfflineReviewPanel evaluations={evaluations} />
      ) : null}
    </div>
  )
}
