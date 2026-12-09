import { useCallback, useEffect, useState } from 'react'
import { AlertCircle, CheckCircle2, Download, FileText, Upload } from 'lucide-react'
import {
  exportOfflineReviewDocx,
  getAdjudicationTasks,
  importOfflineReviewDocx,
  submitAdjudication,
  validateOfflineReviewDocx,
} from '../../services/api'
import { classNames } from '../../lib/format'
import type {
  AdjudicationTaskOut,
  AnnotationLabel,
  EvaluationSummary,
  OfflineReviewImportOut,
  OfflineReviewValidationOut,
} from '../../types'

interface OfflineReviewPanelProps {
  evaluations: EvaluationSummary[]
}

function fileToBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => {
      const result = typeof reader.result === 'string' ? reader.result : ''
      const idx = result.indexOf(',')
      resolve(idx >= 0 ? result.slice(idx + 1) : result)
    }
    reader.onerror = () => reject(new Error(`Failed to read file "${file.name}".`))
    reader.readAsDataURL(file)
  })
}

export function OfflineReviewPanel({ evaluations }: OfflineReviewPanelProps) {
  const [selectedRunId, setSelectedRunId] = useState<string>(() => evaluations[0]?.id ?? '')
  const [datasetVersion, setDatasetVersion] = useState<string>('')
  const [exportingRole, setExportingRole] = useState<'reviewer1' | 'reviewer2' | null>(null)
  const [validatingRole, setValidatingRole] = useState<'reviewer1' | 'reviewer2' | null>(null)
  const [importingRole, setImportingRole] = useState<'reviewer1' | 'reviewer2' | null>(null)

  const [pendingUpload, setPendingUpload] = useState<{
    role: 'reviewer1' | 'reviewer2'
    filename: string
    contentBase64: string
    validation: OfflineReviewValidationOut
  } | null>(null)
  const [importResult, setImportResult] = useState<OfflineReviewImportOut | null>(null)
  const [statusMessage, setStatusMessage] = useState<{ kind: 'success' | 'error'; text: string } | null>(null)

  const [disagreements, setDisagreements] = useState<AdjudicationTaskOut[]>([])
  const [loadingDisagreements, setLoadingDisagreements] = useState(false)
  const [adjudicatingId, setAdjudicatingId] = useState<string | null>(null)
  const [adjForms, setAdjForms] = useState<
    Record<string, { label: AnnotationLabel; notes: string; evidence: string }>
  >({})

  useEffect(() => {
    if (!selectedRunId && evaluations.length > 0) {
      setSelectedRunId(evaluations[0].id)
    }
  }, [evaluations, selectedRunId])

  const selectedRun = evaluations.find((e) => e.id === selectedRunId) ?? null

  const refreshDisagreements = useCallback(async (runId: string) => {
    if (!runId) {
      setDisagreements([])
      return
    }
    setLoadingDisagreements(true)
    try {
      const items = await getAdjudicationTasks(runId, true)
      setDisagreements(items)
    } catch {
      setDisagreements([])
    } finally {
      setLoadingDisagreements(false)
    }
  }, [])

  useEffect(() => {
    void refreshDisagreements(selectedRunId)
  }, [refreshDisagreements, selectedRunId])

  async function handleExportDocx(role: 'reviewer1' | 'reviewer2') {
    if (!selectedRun) return
    setExportingRole(role)
    setStatusMessage(null)
    try {
      const filename = await exportOfflineReviewDocx(selectedRun.id, role, selectedRun.dataset_name)
      setStatusMessage({
        kind: 'success',
        text: `Exported ${role === 'reviewer1' ? 'Reviewer 1' : 'Reviewer 2'} review packet: ${filename}.`,
      })
    } catch (err: unknown) {
      setStatusMessage({
        kind: 'error',
        text: err instanceof Error ? err.message : 'Failed to export DOCX review packet.',
      })
    } finally {
      setExportingRole(null)
    }
  }

  async function handleFileSelect(role: 'reviewer1' | 'reviewer2', file: File | null) {
    if (!file || !selectedRun) return
    setValidatingRole(role)
    setStatusMessage(null)
    setPendingUpload(null)
    setImportResult(null)
    try {
      const contentBase64 = await fileToBase64(file)
      const validation = await validateOfflineReviewDocx({
        evaluation_run_id: selectedRun.id,
        expected_reviewer: role,
        expected_dataset_version: datasetVersion.trim() || undefined,
        filename: file.name,
        content_base64: contentBase64,
      })
      setPendingUpload({ role, filename: file.name, contentBase64, validation })
    } catch (err: unknown) {
      setStatusMessage({
        kind: 'error',
        text: err instanceof Error ? err.message : 'Failed to validate uploaded DOCX.',
      })
    } finally {
      setValidatingRole(null)
    }
  }

  async function handleConfirmImport() {
    if (!pendingUpload || !selectedRun || !pendingUpload.validation.can_import) return
    setImportingRole(pendingUpload.role)
    setStatusMessage(null)
    try {
      const result = await importOfflineReviewDocx({
        evaluation_run_id: selectedRun.id,
        expected_reviewer: pendingUpload.role,
        expected_dataset_version: datasetVersion.trim() || undefined,
        filename: pendingUpload.filename,
        content_base64: pendingUpload.contentBase64,
      })
      setImportResult(result)
      setPendingUpload(null)
      setStatusMessage({
        kind: 'success',
        text: `Imported ${result.imported_count} ${result.reviewer_role} annotations from ${result.filename}. Remaining disagreements: ${result.remaining_disagreements}.`,
      })
      await refreshDisagreements(selectedRun.id)
    } catch (err: unknown) {
      setStatusMessage({
        kind: 'error',
        text: err instanceof Error ? err.message : 'Failed to import annotations.',
      })
    } finally {
      setImportingRole(null)
    }
  }

  async function handleAdjudicate(task: AdjudicationTaskOut) {
    const form = adjForms[task.annotation_id] ?? {
      label: 'RELIABLE' as AnnotationLabel,
      notes: '',
      evidence: '',
    }
    setAdjudicatingId(task.annotation_id)
    setStatusMessage(null)
    try {
      await submitAdjudication(task.annotation_id, form)
      setStatusMessage({
        kind: 'success',
        text: `Adjudicated ${task.question_id} as ${form.label}.`,
      })
      if (selectedRunId) {
        await refreshDisagreements(selectedRunId)
      }
    } catch (err: unknown) {
      setStatusMessage({
        kind: 'error',
        text: err instanceof Error ? err.message : 'Failed to submit adjudication.',
      })
    } finally {
      setAdjudicatingId(null)
    }
  }

  return (
    <section
      aria-labelledby="offline-review-heading"
      className="mt-8 rounded-[var(--radius-md)] border border-line bg-surface p-5"
    >
      <div className="mb-4">
        <h2 id="offline-review-heading" className="text-base font-semibold text-ink">
          Offline Human Review &amp; Adjudication
        </h2>
        <p className="mt-1 text-xs text-ink-secondary">
          Export blinded DOCX review packets for Reviewer 1 and Reviewer 2, validate and import completed files, and resolve disagreements locally.
        </p>
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <label htmlFor="offline-eval-select" className="block text-xs font-medium text-ink">
            Evaluation Run
          </label>
          <select
            id="offline-eval-select"
            value={selectedRunId}
            onChange={(e) => {
              setSelectedRunId(e.target.value)
              setPendingUpload(null)
              setImportResult(null)
            }}
            className="mt-1.5 w-full rounded-[var(--radius-sm)] border border-line bg-canvas px-3 py-2 text-xs text-ink focus:border-ink focus:outline-none"
          >
            {evaluations.map((ev) => (
              <option key={ev.id} value={ev.id}>
                {ev.name || ev.dataset_name} ({ev.dataset_name} · {ev.id.slice(0, 8)})
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="offline-version-input" className="block text-xs font-medium text-ink">
            Benchmark Version Filter (optional)
          </label>
          <input
            id="offline-version-input"
            type="text"
            value={datasetVersion}
            onChange={(e) => setDatasetVersion(e.target.value)}
            placeholder="Uses selected run version if blank (e.g. 1.0)"
            className="mt-1.5 w-full rounded-[var(--radius-sm)] border border-line bg-canvas px-3 py-2 text-xs text-ink placeholder:text-ink-muted focus:border-ink focus:outline-none"
          />
        </div>
      </div>

      <div className="mt-4 grid gap-3 sm:grid-cols-2">
        {(['reviewer1', 'reviewer2'] as const).map((role) => {
          const label = role === 'reviewer1' ? 'Reviewer 1' : 'Reviewer 2'
          return (
            <div key={role} className="rounded-[var(--radius-sm)] border border-line bg-canvas p-3">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-semibold text-ink">{label}</span>
                <button
                  type="button"
                  disabled={!selectedRun || exportingRole !== null}
                  onClick={() => void handleExportDocx(role)}
                  className="inline-flex items-center gap-1.5 rounded-[var(--radius-sm)] border border-line bg-surface px-2.5 py-1.5 text-xs font-medium text-ink hover:bg-surface-muted disabled:opacity-50"
                >
                  <Download className="h-3.5 w-3.5" />
                  {exportingRole === role ? 'Exporting…' : `Export ${label} (.docx)`}
                </button>
              </div>
              <label className="mt-3 flex cursor-pointer items-center justify-between gap-2 rounded-[var(--radius-sm)] border border-dashed border-line px-3 py-2 text-xs text-ink-secondary hover:bg-surface-muted">
                <span className="inline-flex items-center gap-1.5">
                  <Upload className="h-3.5 w-3.5" />
                  {validatingRole === role ? 'Validating…' : `Upload Completed ${label} (.docx)`}
                </span>
                <input
                  type="file"
                  accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                  aria-label={`Upload completed ${label} DOCX`}
                  className="sr-only"
                  disabled={!selectedRun || validatingRole !== null || importingRole !== null}
                  onChange={(e) => {
                    const file = e.target.files?.[0] ?? null
                    void handleFileSelect(role, file)
                    e.target.value = ''
                  }}
                />
              </label>
            </div>
          )
        })}
      </div>

      {statusMessage ? (
        <div
          role={statusMessage.kind === 'error' ? 'alert' : 'status'}
          className={classNames(
            'mt-4 flex items-start gap-2 rounded-[var(--radius-sm)] border px-3 py-2.5 text-xs',
            statusMessage.kind === 'success'
              ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-800 dark:text-emerald-200'
              : 'border-rose-500/30 bg-rose-500/10 text-rose-800 dark:text-rose-200',
          )}
        >
          {statusMessage.kind === 'success' ? (
            <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          ) : (
            <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          )}
          <span>{statusMessage.text}</span>
        </div>
      ) : null}

      {pendingUpload ? (
        <div className="mt-4 rounded-[var(--radius-sm)] border border-line bg-canvas p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-semibold text-ink">
              <FileText className="h-4 w-4" />
              <span>
                Validation Preview: {pendingUpload.filename} ({pendingUpload.role})
              </span>
            </div>
            <button
              type="button"
              disabled={!pendingUpload.validation.can_import || importingRole !== null}
              onClick={() => void handleConfirmImport()}
              className="rounded-[var(--radius-sm)] border border-line bg-ink px-3 py-1.5 text-xs font-medium text-canvas disabled:cursor-not-allowed disabled:opacity-40"
            >
              {importingRole ? 'Importing…' : 'Confirm Import'}
            </button>
          </div>

          <div className="mt-3 grid grid-cols-2 gap-2 text-xs sm:grid-cols-6">
            <div className="rounded border border-line bg-surface p-2">
              <div className="text-[11px] text-ink-muted">In Export</div>
              <div className="font-semibold text-ink">{pendingUpload.validation.exported_question_count}</div>
            </div>
            <div className="rounded border border-line bg-surface p-2">
              <div className="text-[11px] text-ink-muted">Valid</div>
              <div className="font-semibold text-emerald-600">{pendingUpload.validation.valid_count}</div>
            </div>
            <div className="rounded border border-line bg-surface p-2">
              <div className="text-[11px] text-ink-muted">Missing</div>
              <div className="font-semibold text-amber-600">{pendingUpload.validation.missing_count}</div>
            </div>
            <div className="rounded border border-line bg-surface p-2">
              <div className="text-[11px] text-ink-muted">Invalid</div>
              <div className="font-semibold text-rose-600">{pendingUpload.validation.invalid_count}</div>
            </div>
            <div className="rounded border border-line bg-surface p-2">
              <div className="text-[11px] text-ink-muted">Duplicates</div>
              <div className="font-semibold text-rose-600">{pendingUpload.validation.duplicate_in_file_count}</div>
            </div>
            <div className="rounded border border-line bg-surface p-2">
              <div className="text-[11px] text-ink-muted">Already Imported</div>
              <div className="font-semibold text-ink">{pendingUpload.validation.already_submitted_count}</div>
            </div>
          </div>

          {pendingUpload.validation.errors.length > 0 ? (
            <ul className="mt-3 list-disc space-y-1 pl-5 text-xs text-rose-700 dark:text-rose-300">
              {pendingUpload.validation.errors.map((err, i) => (
                <li key={i}>{err}</li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}

      {importResult ? (
        <div className="mt-3 rounded-[var(--radius-sm)] border border-emerald-500/30 bg-emerald-500/5 p-3 text-xs text-ink">
          <div>
            <strong>Last Import:</strong> {importResult.imported_count} annotations stored for{' '}
            <code>{importResult.reviewer_role}</code> from <code>{importResult.filename}</code>.
          </div>
          <div className="mt-1 text-ink-secondary">
            Remaining Disagreements: <strong>{importResult.remaining_disagreements}</strong>
          </div>
        </div>
      ) : null}

      <div className="mt-6 border-t border-line pt-4">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold text-ink">
            Disagreements Requiring Adjudication ({disagreements.length})
          </h3>
          {loadingDisagreements ? <span className="text-xs text-ink-muted">Loading…</span> : null}
        </div>

        {disagreements.length === 0 ? (
          <p className="mt-2 text-xs text-ink-secondary">
            No pending reviewer disagreements for this evaluation run.
          </p>
        ) : (
          <div className="mt-3 space-y-3">
            {disagreements.map((task) => {
              const form = adjForms[task.annotation_id] ?? {
                label: 'RELIABLE' as AnnotationLabel,
                notes: '',
                evidence: '',
              }
              return (
                <div
                  key={task.annotation_id}
                  className="rounded-[var(--radius-sm)] border border-line bg-canvas p-3 text-xs"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono font-semibold text-ink">{task.question_id}</span>
                    <div className="flex items-center gap-2">
                      <span className="rounded border border-line bg-surface px-2 py-0.5">
                        R1: <strong>{task.reviewer1_label}</strong>
                      </span>
                      <span className="rounded border border-line bg-surface px-2 py-0.5">
                        R2: <strong>{task.reviewer2_label}</strong>
                      </span>
                    </div>
                  </div>
                  <p className="mt-2 font-medium text-ink">{task.question}</p>
                  <p className="mt-1 text-ink-secondary">
                    <strong>Generated:</strong> {task.generated_answer}
                  </p>
                  <p className="mt-1 text-ink-secondary">
                    <strong>Reference:</strong> {task.reference_answer}
                  </p>
                  <div className="mt-2 grid gap-2 sm:grid-cols-2">
                    <div className="rounded border border-line bg-surface p-2 text-ink-secondary">
                      <strong>R1 Notes:</strong> {task.reviewer1_notes || '—'}
                    </div>
                    <div className="rounded border border-line bg-surface p-2 text-ink-secondary">
                      <strong>R2 Notes:</strong> {task.reviewer2_notes || '—'}
                    </div>
                  </div>
                  <div className="mt-3 flex flex-col gap-2 sm:flex-row sm:items-center">
                    <select
                      aria-label={`Adjudicated label for ${task.question_id}`}
                      value={form.label}
                      onChange={(e) =>
                        setAdjForms((prev) => ({
                          ...prev,
                          [task.annotation_id]: {
                            ...form,
                            label: e.target.value as AnnotationLabel,
                          },
                        }))
                      }
                      className="rounded border border-line bg-surface px-2.5 py-1.5 text-xs text-ink"
                    >
                      <option value="RELIABLE">RELIABLE</option>
                      <option value="HALLUCINATED">HALLUCINATED</option>
                      <option value="NEEDS_REVIEW">NEEDS_REVIEW</option>
                    </select>
                    <input
                      type="text"
                      placeholder="Adjudication explanation..."
                      value={form.notes}
                      onChange={(e) =>
                        setAdjForms((prev) => ({
                          ...prev,
                          [task.annotation_id]: { ...form, notes: e.target.value },
                        }))
                      }
                      className="flex-1 rounded border border-line bg-surface px-2.5 py-1.5 text-xs text-ink"
                    />
                    <button
                      type="button"
                      disabled={adjudicatingId === task.annotation_id}
                      onClick={() => void handleAdjudicate(task)}
                      className="rounded border border-line bg-ink px-3 py-1.5 text-xs font-medium text-canvas disabled:opacity-50"
                    >
                      {adjudicatingId === task.annotation_id ? 'Saving…' : 'Resolve'}
                    </button>
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </div>
    </section>
  )
}
