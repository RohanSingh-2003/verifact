import { useState, useMemo } from 'react'
import { AlertCircle, AlertTriangle, Bot, ChevronDown, CheckCircle2, Search, ShieldAlert } from 'lucide-react'
import type { IndependentAiVerdict, MultiModelVerificationSummary } from '../../types'
import { classNames, formatVerifierProvider } from '../../lib/format'
import { VerdictBadge } from './CollapsibleModelVerdicts'

interface IndependentVerdictsCardProps {
  verdicts?: IndependentAiVerdict[]
  summary?: MultiModelVerificationSummary | null
  answerModelName?: string
}

export function IndependentVerdictsCard({
  verdicts = [],
  summary,
  answerModelName = 'Gemma 4:26B',
}: IndependentVerdictsCardProps) {
  const [isSectionExpanded, setIsSectionExpanded] = useState(true)
  const [expandedModelId, setExpandedModelId] = useState<string | null>(null)
  const [filterQuery, setFilterQuery] = useState('')

  const verdictCounts = useMemo(() => {
    let correct = 0
    let incorrect = 0
    let uncertain = 0
    let failed = 0
    let pendingCount = 0

    for (const v of verdicts) {
      const norm = (v.verdict || '').toUpperCase().trim()
      const isFailed = v.status === 'failed' || norm.startsWith('FAILED') || Boolean(v.error)
      if (isFailed) {
        failed += 1
      } else if (norm === 'CORRECT' || norm === 'YES') {
        correct += 1
      } else if (norm === 'INCORRECT' || norm === 'NO') {
        incorrect += 1
      } else if (norm === 'UNCERTAIN' || norm === 'NOT SURE' || norm === 'NOT_SURE') {
        uncertain += 1
      } else if (v.status === 'pending' || norm === 'PENDING') {
        pendingCount += 1
      }
    }

    return {
      correct: summary?.correctCount ?? correct,
      incorrect: summary?.incorrectCount ?? incorrect,
      uncertain: summary?.uncertainCount ?? uncertain,
      failed: summary?.failedCount ?? failed,
      pending: pendingCount,
    }
  }, [verdicts, summary])

  const totalModels = verdicts.length
  const verifiedCount = totalModels - verdictCounts.pending
  const agreementState = (summary?.agreementState || '').toUpperCase()
  const isInsufficientQuorum =
    agreementState === 'INSUFFICIENT_QUORUM' ||
    (summary?.requiredQuorum != null &&
      summary.completedVerifiers < summary.requiredQuorum &&
      agreementState !== 'PENDING')
  const isAllFailed = agreementState === 'FAILED'
  const isPending = agreementState === 'PENDING' || verdictCounts.pending > 0
  const isUncertain = agreementState === 'UNCERTAIN'
  const hasDisagreement =
    !isInsufficientQuorum &&
    (Boolean(summary?.disagreementsDetected) || (verdictCounts.correct > 0 && verdictCounts.incorrect > 0))

  const verdictSummaryString = `Correct: ${verdictCounts.correct} · Incorrect: ${verdictCounts.incorrect} · Uncertain: ${verdictCounts.uncertain}${
    verdictCounts.failed > 0 ? ` · Failed: ${verdictCounts.failed}` : ''
  }`

  const filteredVerdicts = useMemo(() => {
    if (!filterQuery.trim()) return verdicts
    const q = filterQuery.toLowerCase()
    return verdicts.filter(
      (v) => {
        const providerLabel = formatVerifierProvider(v.provider, v.modelName, v.modelId)
        return (
          (v.modelName && v.modelName.toLowerCase().includes(q)) ||
          (v.provider && v.provider.toLowerCase().includes(q)) ||
          (providerLabel && providerLabel.toLowerCase().includes(q)) ||
          (v.modelId && v.modelId.toLowerCase().includes(q)) ||
          (v.verdict && v.verdict.toLowerCase().includes(q))
        )
      },
    )
  }, [verdicts, filterQuery])

  if (!verdicts || verdicts.length === 0) {
    return null
  }

  const toggleModel = (modelId: string) => {
    setExpandedModelId((curr) => (curr === modelId ? null : modelId))
  }

  return (
    <section className="panel p-4 sm:p-5 animate-fade-up">
      {/* Header bar with status and collapsible toggle */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line/70 pb-3.5">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <Bot className="h-4 w-4 text-ink-secondary shrink-0" />
            <h3 className="text-sm font-semibold uppercase tracking-wider text-ink">
              Multi-Model Verification
            </h3>
            {isAllFailed ? (
              <span className="inline-flex items-center gap-1 rounded-full bg-hallucinated-soft px-2 py-0.5 text-[10px] font-bold text-hallucinated">
                <ShieldAlert className="h-3 w-3" />
                Verification Failed
              </span>
            ) : isInsufficientQuorum ? (
              <span className="inline-flex items-center gap-1 rounded-full bg-uncertain-soft px-2 py-0.5 text-[10px] font-bold text-uncertain">
                <AlertTriangle className="h-3 w-3" />
                Insufficient Quorum
              </span>
            ) : isPending ? (
              <span className="inline-flex items-center gap-1 rounded-full border border-line bg-surface px-2 py-0.5 text-[10px] font-bold text-ink-muted">
                Verifying…
              </span>
            ) : hasDisagreement ? (
              <span className="inline-flex items-center gap-1 rounded-full bg-uncertain-soft px-2 py-0.5 text-[10px] font-bold text-uncertain">
                <AlertTriangle className="h-3 w-3" />
                Disagreement
              </span>
            ) : isUncertain ? (
              <span className="inline-flex items-center gap-1 rounded-full bg-uncertain-soft px-2 py-0.5 text-[10px] font-bold text-uncertain">
                <AlertTriangle className="h-3 w-3" />
                Uncertain
              </span>
            ) : verdictCounts.correct > 0 && verdictCounts.incorrect === 0 ? (
              <span className="inline-flex items-center gap-1 rounded-full bg-reliable-soft px-2 py-0.5 text-[10px] font-bold text-reliable">
                <CheckCircle2 className="h-3 w-3" />
                Agreement
              </span>
            ) : verdictCounts.incorrect > 0 && verdictCounts.correct === 0 ? (
              <span className="inline-flex items-center gap-1 rounded-full bg-hallucinated-soft px-2 py-0.5 text-[10px] font-bold text-hallucinated">
                <ShieldAlert className="h-3 w-3" />
                Consensus Incorrect
              </span>
            ) : null}
          </div>
          <p className="mt-1 text-xs text-ink-muted">
            Independent cloud verification models independently evaluated the answer generated by {answerModelName}.
          </p>
        </div>

        <button
          type="button"
          onClick={() => setIsSectionExpanded((prev) => !prev)}
          aria-expanded={isSectionExpanded}
          className="inline-flex items-center gap-2 rounded-lg border border-line bg-surface px-3 py-1.5 text-xs font-medium text-ink hover:bg-surface-muted/50 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          <span className="font-mono text-[11px] text-ink-secondary">
            {verdictSummaryString}
          </span>
          <ChevronDown
            className={classNames(
              'h-3.5 w-3.5 text-ink-muted transition-transform duration-200',
              isSectionExpanded ? 'rotate-180 text-accent' : '',
            )}
          />
        </button>
      </div>

      {/* Disagreement Warning Callout */}
      {hasDisagreement ? (
        <div className="mt-3.5 rounded-lg border border-uncertain/30 bg-uncertain-soft/50 p-3 text-xs text-ink space-y-1">
          <div className="flex items-center gap-1.5 font-semibold text-xs text-uncertain">
            <AlertTriangle className="h-4 w-4 shrink-0 text-uncertain" />
            <span>Conflicting Model Assessments Detected</span>
          </div>
          <p className="text-[12px] leading-relaxed text-ink-secondary">
            The verification models disagreed on this answer ({verdictCounts.correct} evaluated as Correct vs{' '}
            {verdictCounts.incorrect} as Incorrect). Majority agreement is not treated as proof of correctness. Review the conflicting assessments below.
          </p>
        </div>
      ) : null}

      {/* Summary statement */}
      {summary?.summaryText ? (
        <div className="mt-3 rounded-lg border border-line/60 bg-canvas/60 px-3.5 py-2.5 text-xs text-ink-secondary leading-relaxed">
          <span className="font-semibold text-ink">Summary: </span>
          {summary.summaryText}
        </div>
      ) : null}

      {/* Contradictory claims list if any were extracted */}
      {summary?.contradictoryClaims && summary.contradictoryClaims.length > 0 ? (
        <div className="mt-3 rounded-lg border border-hallucinated/30 bg-hallucinated-soft/40 p-3 text-xs space-y-1.5">
          <div className="flex items-center gap-1.5 font-semibold text-xs text-hallucinated">
            <AlertCircle className="h-3.5 w-3.5 shrink-0" />
            <span>Statements Flagged as Contradictory / Unsupported:</span>
          </div>
          <ul className="list-disc pl-5 space-y-1 text-ink-secondary text-[11px]">
            {summary.contradictoryClaims.map((claim, idx) => (
              <li key={idx} className="leading-relaxed">
                {claim}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {/* Progress & expansion indicator */}
      <div className="mt-3 flex items-center justify-between text-xs text-ink-muted">
        <span>
          {verdictCounts.pending > 0
            ? `${verifiedCount}/${totalModels} verifiers completed`
            : `${totalModels} independent verifiers completed`}
        </span>
        <button
          type="button"
          onClick={() => setIsSectionExpanded((prev) => !prev)}
          className="text-accent hover:underline text-[11px] font-medium"
        >
          {isSectionExpanded ? 'Collapse model breakdown' : 'Expand model breakdown'}
        </button>
      </div>

      {/* Expanded list of models */}
      {isSectionExpanded && (
        <div className="mt-3 space-y-3 pt-2 border-t border-line/40 animate-fade-in">
          {totalModels > 6 && (
            <div className="relative">
              <Search className="absolute left-2.5 top-2.5 h-3.5 w-3.5 text-ink-muted pointer-events-none" />
              <input
                type="text"
                placeholder={`Filter ${totalModels} models…`}
                value={filterQuery}
                onChange={(e) => setFilterQuery(e.target.value)}
                className="w-full pl-8 pr-3 py-1.5 text-xs rounded-md border border-line bg-surface text-ink placeholder:text-ink-muted focus:outline-none focus:border-accent"
              />
            </div>
          )}

          <div
            className={classNames(
              'grid gap-2',
              totalModels > 1 ? 'sm:grid-cols-2' : 'grid-cols-1',
              totalModels > 6 ? 'max-h-[500px] overflow-y-auto pr-1' : '',
            )}
          >
            {filteredVerdicts.map((item) => {
              const isEntryExpanded = expandedModelId === item.modelId
              const norm = (item.verdict || '').toUpperCase().trim()
              const isFailed = item.status === 'failed' || norm.startsWith('FAILED') || Boolean(item.error)
              const reasoningText = item.reasoning || item.rationale || ''

              return (
                <div
                  key={item.modelId}
                  className={classNames(
                    'rounded-lg border transition-all duration-150',
                    isEntryExpanded
                      ? 'border-accent/60 bg-surface shadow-xs ring-1 ring-accent/20'
                      : 'border-line bg-surface hover:border-line-strong hover:bg-surface-muted/20',
                  )}
                >
                  <button
                    type="button"
                    onClick={() => toggleModel(item.modelId)}
                    aria-expanded={isEntryExpanded}
                    className="w-full flex items-start justify-between gap-2.5 p-3 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent rounded-lg"
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-semibold text-xs text-ink truncate">
                          {item.modelName}
                        </span>
                        <span className="text-[10px] text-ink-muted truncate">
                          · {formatVerifierProvider(item.provider, item.modelName, item.modelId)}
                        </span>
                      </div>
                      <div className="flex items-center gap-2 mt-0.5">
                        <span className="text-[10px] text-ink-muted">
                          {isEntryExpanded ? 'Click to collapse assessment' : 'Click to expand assessment'}
                        </span>
                        {item.confidence != null ? (
                          <span className="font-mono text-[10px] text-ink-secondary bg-surface-muted px-1.5 py-0.2 rounded">
                            Conf: {(item.confidence * 100).toFixed(0)}%
                          </span>
                        ) : null}
                      </div>
                    </div>

                    <div className="flex items-center gap-2 shrink-0">
                      <VerdictBadge verdict={item.verdict} status={item.status} />
                      <ChevronDown
                        className={classNames(
                          'h-3.5 w-3.5 text-ink-muted transition-transform duration-200 shrink-0',
                          isEntryExpanded ? 'rotate-180 text-accent' : '',
                        )}
                      />
                    </div>
                  </button>

                  {isEntryExpanded && (
                    <div className="border-t border-line/50 px-3 py-3 space-y-2.5 bg-surface-muted/30 rounded-b-lg text-xs">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-[10px] font-bold uppercase tracking-wider text-ink-muted">
                          Verdict
                        </span>
                        <VerdictBadge verdict={item.verdict} status={item.status} />
                      </div>

                      {item.confidence != null ? (
                        <div className="flex items-center justify-between gap-2 text-xs">
                          <span className="text-[10px] font-bold uppercase tracking-wider text-ink-muted">
                            Model Confidence
                          </span>
                          <span className="font-mono text-[11px] font-semibold text-ink">
                            {(item.confidence * 100).toFixed(0)}%
                          </span>
                        </div>
                      ) : null}

                      {isFailed ? (
                        <div className="rounded-md border border-hallucinated/30 bg-hallucinated-soft/40 p-2.5 text-xs text-ink space-y-1">
                          <div className="flex items-center gap-1 font-bold text-[10px] uppercase tracking-wider text-hallucinated">
                            <AlertCircle className="h-3.5 w-3.5 shrink-0" />
                            <span>Error Explanation</span>
                          </div>
                          <p className="leading-relaxed font-mono text-[11px] text-ink-secondary">
                            {item.error || 'Verification request failed.'}
                          </p>
                        </div>
                      ) : (
                        <div className="space-y-1">
                          <span className="text-[10px] font-bold uppercase tracking-wider text-ink-muted block">
                            Reasoning
                          </span>
                          {reasoningText.trim().length > 0 ? (
                            <p className="leading-relaxed text-ink text-xs italic bg-surface p-2.5 rounded-md border border-line/60">
                              &ldquo;{reasoningText.trim()}&rdquo;
                            </p>
                          ) : (
                            <p className="text-ink-muted text-xs italic bg-surface p-2.5 rounded-md border border-line/60">
                              No explanation was returned by this model.
                            </p>
                          )}
                        </div>
                      )}

                      {item.contradictoryClaims && item.contradictoryClaims.length > 0 ? (
                        <div className="space-y-1 pt-1">
                          <span className="text-[10px] font-bold uppercase tracking-wider text-uncertain block">
                            Contradictory / Unsupported Claims:
                          </span>
                          <ul className="list-disc pl-4 space-y-0.5 text-[11px] text-ink-secondary">
                            {item.contradictoryClaims.map((claim, cIdx) => (
                              <li key={cIdx}>{claim}</li>
                            ))}
                          </ul>
                        </div>
                      ) : null}

                      <div className="grid grid-cols-2 gap-x-3 gap-y-1 pt-2 border-t border-line/40 text-[10px] text-ink-muted font-mono">
                        <span>Status: {item.status}</span>
                        <span>Consensus: {item.contributedToConsensus === false || isFailed ? 'No' : 'Yes'}</span>
                        {item.finishReason ? <span>Finish: {item.finishReason}</span> : null}
                        {item.failureCategory ? <span>Category: {item.failureCategory}</span> : null}
                        {item.promptTokens != null || item.completionTokens != null ? (
                          <span>
                            Tokens: {item.promptTokens ?? '?'} in / {item.completionTokens ?? '?'} out
                          </span>
                        ) : null}
                        {item.retryCount != null ? <span>Retries: {item.retryCount}</span> : null}
                        {item.rawCompletionAvailable != null ? (
                          <span>Raw output: {item.rawCompletionAvailable ? 'Available' : 'Empty'}</span>
                        ) : null}
                      </div>
                    </div>
                  )}
                </div>
              )
            })}
          </div>
        </div>
      )}
    </section>
  )
}
